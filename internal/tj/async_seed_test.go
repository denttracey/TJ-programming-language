package tj

import (
	"bytes"
	"crypto/sha1"
	"encoding/hex"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

// Exercise the VM built-ins directly: workers cannot write the file, even
// if they finish after cancellation. The interpreter thread alone commits.
func TestVMAsyncSeedLifecycle(t *testing.T) {
	const piece = 16384
	data := make([]byte, piece*4)
	for i := range data {
		data[i] = byte(i*31 + i/piece)
	}
	var hashes string
	for i := 0; i < len(data); i += piece {
		h := sha1.Sum(data[i : i+piece])
		hashes += hex.EncodeToString(h[:])
	}
	var active, peak int32
	started := make(chan struct{}, 8)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var start, end int
		if _, e := fmt.Sscanf(r.Header.Get("Range"), "bytes=%d-%d", &start, &end); e != nil || start < 0 || end < start || end >= len(data) {
			w.WriteHeader(400)
			return
		}
		n := atomic.AddInt32(&active, 1)
		defer atomic.AddInt32(&active, -1)
		for old := atomic.LoadInt32(&peak); n > old && !atomic.CompareAndSwapInt32(&peak, old, n); old = atomic.LoadInt32(&peak) {
		}
		if r.URL.Path == "/slow" {
			started <- struct{}{}
			select {
			case <-r.Context().Done():
				return
			case <-time.After(time.Second):
			}
		} else {
			time.Sleep(40 * time.Millisecond)
		}
		w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", start, end, len(data)))
		w.WriteHeader(206)
		_, _ = w.Write(data[start : end+1])
	}))
	defer server.Close()
	vm, e := NewVM(&Bytecode{Version: 2})
	if e != nil {
		t.Fatal(e)
	}
	defer vm.cancelAsyncSeed()
	pos := Pos{Line: 1, Col: 1}
	dest := filepath.Join(t.TempDir(), "output.iso")
	call := func(name string, args ...TJValue) int64 {
		t.Helper()
		r, e := vm.call(name, args, pos)
		if e != nil || r.Tag != ValueInt {
			t.Fatalf("%s: %v %v", name, r, e)
		}
		return r.I
	}
	start := func(path string) int64 {
		return call("httpSeedBatchStart", vm.memory.StringValue(server.URL+path), vm.memory.StringValue(dest), IntValue(0), IntValue(piece), IntValue(int64(len(data))), vm.memory.StringValue(hashes))
	}
	if start("/slow") != 1 {
		t.Fatal("could not start")
	}
	select {
	case <-started:
	case <-time.After(3 * time.Second):
		t.Fatal("no asynchronous request")
	}
	if call("httpSeedBatchPoll", IntValue(0)) != -1 {
		t.Fatal("expected pending result")
	}
	if start("/fast") != 0 {
		t.Fatal("accepted overlapping batch")
	}
	if call("httpSeedBatchCancel") != 1 {
		t.Fatal("cancel failed")
	}
	if call("httpSeedBatchPoll", IntValue(0)) != 0 {
		t.Fatal("cancelled batch must no longer be visible to poll")
	}
	if start("/fast") != 1 {
		t.Fatal("could not restart after cancellation")
	}
	deadline := time.Now().Add(3 * time.Second)
	if _, e := os.Stat(dest); !os.IsNotExist(e) {
		t.Fatal("cancelled job committed a file")
	}
	var n int64 = -1
	for n < 0 && time.Now().Before(deadline) {
		n = call("httpSeedBatchPoll", IntValue(10))
	}
	if n != 4 {
		t.Fatalf("committed %d pieces", n)
	}
	actual, e := os.ReadFile(dest)
	if e != nil || !bytes.Equal(data, actual) {
		t.Fatal("binary file differs")
	}
	if atomic.LoadInt32(&peak) < 2 {
		t.Fatal("HTTP ranges did not overlap")
	}
	if call("httpSeedBatchCancel") != 0 {
		t.Fatal("finished batch not cleared")
	}
}
