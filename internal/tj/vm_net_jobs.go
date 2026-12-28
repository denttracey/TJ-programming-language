package tj

import (
	"bytes"
	"context"
	"encoding/hex"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
	"strings"
	"time"
)

type vmNetJob struct {
	done      chan string
	cancel    context.CancelFunc
	cancelled bool
}

func (v *VM) reapNetJobs() {
	for id, j := range v.netJobs {
		if j.cancelled {
			select {
			case <-j.done:
				delete(v.netJobs, id)
			default:
			}
		}
	}
}
func (v *VM) startNetJob(kind int64, host string, port int64, payload string, timeout int64) int64 {
	v.reapNetJobs()
	if len(v.netJobs) >= 16 || len(host) == 0 || len(host) > 16384 || timeout < 1 || timeout > 120000 || kind < 0 || kind > 4 {
		return -1
	}
	var data []byte
	if kind == 3 {
		if len(payload) > 41 || !regexp.MustCompile(`^[0-9]+-[0-9]+$`).MatchString(payload) {
			return -1
		}
		data = []byte(payload)
	}
	if kind == 4 {
		if port != 0 || payload != "" || len(host) > 253 {
			return -1
		}
	} else if kind != 1 && kind != 3 {
		var err error
		if port < 1 || port > 65535 || len(payload) > 131014 {
			return -1
		}
		data, err = hex.DecodeString(payload)
		if err != nil || (kind == 2 && len(data) != 114) {
			return -1
		}
	} else if !strings.HasPrefix(host, "http://") && !strings.HasPrefix(host, "https://") {
		return -1
	}
	if v.netJobs == nil {
		v.netJobs = make(map[int64]*vmNetJob)
	}
	v.nextNetJob++
	id := v.nextNetJob
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(timeout)*time.Millisecond)
	j := &vmNetJob{done: make(chan string, 1), cancel: cancel}
	v.netJobs[id] = j
	go func() { defer cancel(); j.done <- vmNetRequest(ctx, kind, host, port, data) }()
	return id
}
func vmNetRequest(ctx context.Context, kind int64, host string, port int64, data []byte) string {
	if kind == 4 {
		addresses, err := net.DefaultResolver.LookupIPAddr(ctx, host)
		if err != nil {
			return ""
		}
		var out strings.Builder
		n := 0
		for _, address := range addresses {
			if n >= 32 {
				break
			}
			if address.Zone != "" {
				continue
			}
			out.WriteString(address.IP.String())
			out.WriteByte('\n')
			n++
		}
		return hex.EncodeToString([]byte(out.String()))
	}
	if kind == 1 || kind == 3 {
		client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		req, e := http.NewRequestWithContext(ctx, http.MethodGet, host, nil)
		if e != nil {
			return ""
		}
		req.Header.Set("User-Agent", "TJ-BitTorrent/1.0")
		if kind == 3 {
			req.Header.Set("Range", "bytes="+string(data))
		}
		resp, e := client.Do(req)
		if e != nil {
			return "0|" + hex.EncodeToString([]byte(e.Error()))
		}
		defer resp.Body.Close()
		body, e := io.ReadAll(io.LimitReader(resp.Body, 4*1024*1024+1))
		if e != nil || len(body) > 4*1024*1024 {
			return ""
		}
		return fmt.Sprintf("%d|%s", resp.StatusCode, hex.EncodeToString(body))
	}
	network := "udp"
	if strings.HasPrefix(host, "4:") {
		network = "udp4"
		host = host[2:]
	} else if strings.HasPrefix(host, "6:") {
		network = "udp6"
		host = host[2:]
	}
	conn, e := (&net.Dialer{}).DialContext(ctx, network, net.JoinHostPort(host, fmt.Sprint(port)))
	if e != nil {
		return ""
	}
	defer conn.Close()
	if deadline, ok := ctx.Deadline(); ok {
		_ = conn.SetDeadline(deadline)
	}
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	request := data
	if kind == 2 {
		request = data[:16]
	}
	if _, e = conn.Write(request); e != nil {
		return ""
	}
	buf := make([]byte, 65536)
	read := func(action byte, tx []byte, min int) (int, error) {
		for {
			n, err := conn.Read(buf)
			if err != nil {
				return 0, err
			}
			if kind != 2 {
				return n, nil
			}
			if n < 8 || !bytes.Equal(buf[4:8], tx) {
				continue
			}
			if bytes.Equal(buf[:4], []byte{0, 0, 0, 3}) {
				return n, nil
			}
			if n >= min && bytes.Equal(buf[:4], []byte{0, 0, 0, action}) {
				return n, nil
			}
		}
	}
	var n int
	if kind == 2 {
		n, e = read(0, data[12:16], 16)
		if e != nil || n < 16 || !bytes.Equal(buf[:4], []byte{0, 0, 0, 0}) {
			return ""
		}
		announce := append([]byte(nil), data[16:]...)
		copy(announce[:8], buf[8:16])
		if _, e = conn.Write(announce); e != nil {
			return ""
		}
		n, e = read(1, announce[12:16], 20)
	} else {
		n, e = conn.Read(buf)
	}
	if e != nil {
		return ""
	}
	return hex.EncodeToString(buf[:n])
}
func (v *VM) pollNetJob(id int64) string {
	j, ok := v.netJobs[id]
	if !ok || j.cancelled {
		return "E"
	}
	select {
	case r := <-j.done:
		delete(v.netJobs, id)
		return "D" + r
	default:
		return "P"
	}
}
func (v *VM) cancelNetJob(id int64) bool {
	j, ok := v.netJobs[id]
	if !ok || j.cancelled {
		return false
	}
	j.cancelled = true
	j.cancel()
	v.reapNetJobs()
	return true
}
func (v *VM) cancelNetJobs() {
	for _, j := range v.netJobs {
		j.cancel()
	}
	v.netJobs = nil
}
