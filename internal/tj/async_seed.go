package tj

import (
	"context"
	"crypto/sha1"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

// Worker goroutines own ordinary Go byte slices, not TJ heap objects. Only
// the VM thread commits completed pieces, so cancellation cannot write late.
type asyncSeedResult struct {
	index  int
	data   []byte
	diskOK bool
}
type asyncSeedBatch struct {
	cancel           context.CancelFunc
	path             string
	off, size, total int64
	count, received  int
	results          [8]asyncSeedResult
	ready            chan asyncSeedResult
}

func (v *VM) startAsyncSeed(url, path string, off, n, total int64, hashes string) int64 {
	v.reapAsyncSeeds()
	// Permit one immediate restart after cancellation. Bound total active
	// and retiring work to two batches even if callers cancel in a loop.
	if v.seedAsync != nil || len(v.seedRetired) >= 2 {
		return 0
	}
	count := int64(len(hashes) / 40)
	if len(hashes)%40 != 0 || count < 1 || count > 8 || off < 0 || off >= total || n < 1 || n > 4*1024*1024 || n*count > 16*1024*1024 || count > (total-off-1)/n+1 || (!strings.HasPrefix(url, "http://") && !strings.HasPrefix(url, "https://")) {
		return 0
	}
	ctx, cancel := context.WithCancel(context.Background())
	b := &asyncSeedBatch{cancel: cancel, path: path, off: off, size: n, total: total, count: int(count), ready: make(chan asyncSeedResult, int(count))}
	v.seedAsync = b
	client := &http.Client{Timeout: 20 * time.Second, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if len(via) > 3 || (req.URL.Scheme != "http" && req.URL.Scheme != "https") || (strings.HasPrefix(url, "https://") && req.URL.Scheme != "https") {
			return http.ErrUseLastResponse
		}
		return nil
	}}
	for i := 0; i < int(count); i++ {
		pos := off + int64(i)*n
		length := n
		if total-pos < length {
			length = total - pos
		}
		hash := hashes[i*40 : (i+1)*40]
		go func(index int, pos, length int64, hash string) {
			result := asyncSeedResult{index: index}
			defer func() { b.ready <- result }()
			valid := func(data []byte) bool {
				sum := sha1.Sum(data)
				return int64(len(data)) == length && hex.EncodeToString(sum[:]) == hash
			}
			if f, e := os.Open(path); e == nil {
				data := make([]byte, int(length))
				st, se := f.Stat()
				_, re := f.ReadAt(data, pos)
				f.Close()
				if se == nil && st.Size() == total && re == nil && valid(data) {
					result.diskOK = true
					return
				}
			}
			req, e := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
			if e != nil {
				return
			}
			req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", pos, pos+length-1))
			req.Header.Set("Accept-Encoding", "identity")
			resp, e := client.Do(req)
			if e != nil {
				return
			}
			defer resp.Body.Close()
			if resp.StatusCode != 206 && !(resp.StatusCode == 200 && pos == 0 && length == total) {
				return
			}
			data, e := io.ReadAll(io.LimitReader(resp.Body, length+1))
			if e == nil && valid(data) {
				result.data = data
			}
		}(i, pos, length, hash)
	}
	return 1
}

// Drain worker results on the VM thread. Retired batches are drained without
// ever running the disk commit path, regardless of their completion status.
func collectAsyncSeed(b *asyncSeedBatch, timeout int64) bool {
	if timeout > 0 && b.received < b.count {
		timer := time.NewTimer(time.Duration(timeout) * time.Millisecond)
		select {
		case r := <-b.ready:
			b.results[r.index] = r
			b.received++
		case <-timer.C:
		}
		timer.Stop()
	}
	for b.received < b.count {
		select {
		case r := <-b.ready:
			b.results[r.index] = r
			b.received++
		default:
			return false
		}
	}
	return true
}
func (v *VM) reapAsyncSeeds() {
	alive := v.seedRetired[:0]
	for _, b := range v.seedRetired {
		if !collectAsyncSeed(b, 0) {
			alive = append(alive, b)
		}
	}
	// Clear discarded pointers in the underlying backing slice.
	for i := len(alive); i < len(v.seedRetired); i++ {
		v.seedRetired[i] = nil
	}
	v.seedRetired = alive
}
func (v *VM) pollAsyncSeed(timeout int64) int64 {
	v.reapAsyncSeeds()
	b := v.seedAsync
	if b == nil {
		return 0
	}
	if !collectAsyncSeed(b, timeout) {
		return -1
	}
	defer func() { b.cancel(); v.seedAsync = nil }()
	var committed int64
	for i := 0; i < b.count; i++ {
		r := b.results[i]
		if r.diskOK {
			committed++
			continue
		}
		if len(r.data) == 0 {
			break
		}
		f, e := os.OpenFile(b.path, os.O_CREATE|os.O_RDWR, 0644)
		if e != nil {
			break
		}
		e = f.Truncate(b.total)
		z := 0
		if e == nil {
			z, e = f.WriteAt(r.data, b.off+int64(i)*b.size)
		}
		ce := f.Close()
		if e != nil || ce != nil || z != len(r.data) {
			break
		}
		committed++
	}
	return committed
}
func (v *VM) cancelAsyncSeed() int64 {
	v.reapAsyncSeeds()
	b := v.seedAsync
	if b == nil {
		return 0
	}
	v.seedAsync = nil
	b.cancel()
	if !collectAsyncSeed(b, 0) {
		v.seedRetired = append(v.seedRetired, b)
	}
	return 1
}
