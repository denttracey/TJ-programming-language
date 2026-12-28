package tj

import (
	"bytes"
	"encoding/hex"
	"fmt"
	"net"
	"testing"
	"time"
)

func TestVMUDPTrackerSameSocket(t *testing.T) {
	for _, family := range []struct{ network, host string }{{"udp4", "127.0.0.1"}, {"udp6", "::1"}} {
		t.Run(family.network, func(t *testing.T) {
			sock, err := net.ListenUDP(family.network, &net.UDPAddr{IP: net.ParseIP(family.host)})
			if err != nil {
				if family.network == "udp6" {
					t.Skipf("IPv6 unavailable: %v", err)
				}
				t.Fatal(err)
			}
			defer sock.Close()
			_ = sock.SetDeadline(time.Now().Add(3 * time.Second))
			done := make(chan error, 1)
			token := []byte{1, 2, 3, 4, 5, 6, 7, 8}
			request := make([]byte, 114)
			copy(request, []byte{0, 0, 4, 23, 39, 16, 25, 128, 0, 0, 0, 0, 11, 22, 33, 44})
			copy(request[24:32], []byte{0, 0, 0, 1, 55, 66, 77, 88})
			go func() {
				buf := make([]byte, 1024)
				n, addr, e := sock.ReadFromUDP(buf)
				if e != nil {
					done <- e
					return
				}
				if n != 16 || !bytes.Equal(buf[:n], request[:16]) {
					done <- fmt.Errorf("bad connect packet")
					return
				}
				bad := append([]byte{0, 0, 0, 0, 0, 0, 0, 0}, token...)
				good := append([]byte{0, 0, 0, 0, 11, 22, 33, 44}, token...)
				if _, e = sock.WriteToUDP(bad, addr); e != nil {
					done <- e
					return
				}
				if _, e = sock.WriteToUDP(good, addr); e != nil {
					done <- e
					return
				}
				n, addr2, e := sock.ReadFromUDP(buf)
				if e != nil {
					done <- e
					return
				}
				if n != 98 || addr.String() != addr2.String() || !bytes.Equal(buf[:8], token) || !bytes.Equal(buf[8:n], request[24:]) {
					done <- fmt.Errorf("announce socket or payload mismatch: %v %v", addr, addr2)
					return
				}
				bad = make([]byte, 20)
				bad[3] = 1
				good = append([]byte(nil), bad...)
				copy(good[4:8], request[28:32])
				if _, e = sock.WriteToUDP(bad, addr); e != nil {
					done <- e
					return
				}
				_, e = sock.WriteToUDP(good, addr)
				done <- e
			}()
			v := &VM{}
			defer v.cancelNetJobs()
			prefix := "4:"
			if family.network == "udp6" {
				prefix = "6:"
			}
			id := v.startNetJob(2, prefix+family.host, int64(sock.LocalAddr().(*net.UDPAddr).Port), hex.EncodeToString(request), 2500)
			if id < 1 {
				t.Fatal("start failed")
			}
			deadline := time.Now().Add(3 * time.Second)
			var r string
			for time.Now().Before(deadline) {
				r = v.pollNetJob(id)
				if r != "P" {
					break
				}
				time.Sleep(time.Millisecond)
			}
			if e := <-done; e != nil {
				t.Fatal(e)
			}
			if r != "D0000000137424d58000000000000000000000000" {
				t.Fatalf("bad reply %q", r)
			}
		})
	}
}
