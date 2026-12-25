package linkprobe

import (
	"context"
	"encoding/binary"
	"net"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func buildEthHeader(dst, src [6]byte, ethType uint16, vlanID uint16) []byte {
	var b []byte
	b = append(b, dst[:]...)
	b = append(b, src[:]...)
	if vlanID > 0 {
		b = append(b, 0x81, 0x00, byte(vlanID>>8), byte(vlanID), byte(ethType>>8), byte(ethType))
	} else {
		b = append(b, byte(ethType>>8), byte(ethType))
	}
	return b
}

func TestValidateIfaceAndSatIP(t *testing.T) {
	if _, err := ValidateIface("vunl4022_0"); err != nil {
		t.Fatalf("expected valid vunl iface, got %v", err)
	}
	for _, bad := range []string{"", "../../etc/passwd", "vunl1_0;id", "eth0", "vunl-1_0"} {
		if _, err := ValidateIface(bad); err == nil {
			t.Fatalf("expected rejection for %q", bad)
		}
	}
	if got, err := ValidateSatIP(" 192.168.1.18 "); err != nil || got != "192.168.1.18" {
		t.Fatalf("unexpected sat IP result: %q %v", got, err)
	}
	if _, err := ValidateSatIP("192.168.1.18;reboot"); err == nil {
		t.Fatal("expected sat IP injection rejection")
	}
}

func TestParseEthernetFrameAndMACAttribution(t *testing.T) {
	macA := [6]byte{0x00, 0x0c, 0x29, 0xaa, 0xbb, 0x01}
	macB := [6]byte{0x00, 0x1b, 0x17, 0xcc, 0xdd, 0x02}

	// 1. 802.1Q Tagged ARP from B -> A
	arp := make([]byte, 28)
	binary.BigEndian.PutUint16(arp[0:2], 1)
	binary.BigEndian.PutUint16(arp[2:4], 0x0800)
	arp[4], arp[5] = 6, 4
	binary.BigEndian.PutUint16(arp[6:8], 2)
	copy(arp[8:14], macB[:])
	copy(arp[14:18], []byte{10, 10, 1, 2})
	copy(arp[18:24], macA[:])
	copy(arp[24:28], []byte{10, 10, 1, 1})
	pkt := append(buildEthHeader(macA, macB, 0x0806, 100), arp...)

	fi, ok := ParseEthernetFrame(pkt)
	if !ok || fi.Kind != "arp" || fi.SrcIP != "10.10.1.2" || fi.DstIP != "10.10.1.1" {
		t.Fatalf("ARP parse failed: ok=%v fi=%+v", ok, fi)
	}

	var res ProbeResult
	AttributeFrame(fi, "00:0c:29:aa:bb:01", &res)
	if res.PeerIP != "10.10.1.2" || res.LocalIP != "10.10.1.1" || res.PeerMAC != "00:1b:17:cc:dd:02" {
		t.Fatalf("MAC attribution mismatch: %+v", res)
	}

	var resNoMAC ProbeResult
	AttributeFrame(fi, "", &resNoMAC)
	if resNoMAC.LocalIP != "" || resNoMAC.PeerIP != "10.10.1.2" || resNoMAC.PeerMAC != "00:1b:17:cc:dd:02" {
		t.Fatalf("unknown-MAC attribution must not guess LocalIP: %+v", resNoMAC)
	}

	// 2. Reject APIPA 169.254.10.5 and Multicast 224.0.0.251
	ipPkt := make([]byte, 20)
	ipPkt[0] = 0x45
	copy(ipPkt[12:16], []byte{169, 254, 10, 5})
	copy(ipPkt[16:20], []byte{224, 0, 0, 251})
	if _, ok := ParseEthernetFrame(append(buildEthHeader(macA, macB, 0x0800, 0), ipPkt...)); ok {
		t.Fatal("expected APIPA/multicast IPv4 frame to be ignored")
	}

	// 3. LLDP System Name + Management IPv4 TLV
	lldp := []byte{
		(5 << 1), 7, 'l', 'e', 'a', 'f', '-', 's', '2',
		(8 << 1), 12, 5, 1, 10, 10, 1, 2, 2, 0, 0, 0, 1, 0,
		0, 0,
	}
	fiL, ok := ParseEthernetFrame(append(buildEthHeader(macA, macB, 0x88cc, 0), lldp...))
	if !ok || fiL.Kind != "lldp" || fiL.PeerSystem != "leaf-s2" || fiL.SrcIP != "10.10.1.2" {
		t.Fatalf("LLDP parse failed: ok=%v fi=%+v", ok, fiL)
	}

	// 4. Reject unsolicited fe80:: link-local IPv6
	if IsUsableIP(net.ParseIP("fe80::5054:ff:fe12:3456")) {
		t.Fatal("expected fe80:: link-local IPv6 to be filtered")
	}
	if !IsUsableIP(net.ParseIP("fc00:10::1")) {
		t.Fatal("expected ULA fc00:10::1 IPv6 to be usable")
	}
}

func TestSysfsAndARPFixtures(t *testing.T) {
	if ParseSysfsInt("9000\n") != 9000 || ParseSysfsInt("bad") != 0 {
		t.Fatal("sysfs int parse mismatch")
	}
	c1 := ParseSysfsCarrier("1\n")
	c0 := ParseSysfsCarrier("0\n")
	if c1 == nil || !*c1 || c0 == nil || *c0 {
		t.Fatal("carrier parse mismatch")
	}
	arpRaw := "IP address       HW type     Flags       HW address            Mask     Device\n" +
		"169.254.1.2      0x1         0x2         00:11:22:33:44:55     *        vunl4022_0\n" +
		"10.10.1.2        0x1         0x2         00:1b:17:cc:dd:02     *        vunl4022_0\n"
	ip, mac := ParseARPTable(arpRaw, "vunl4022_0")
	if ip != "10.10.1.2" || mac != "00:1b:17:cc:dd:02" {
		t.Fatalf("ARP table filter failed: ip=%s mac=%s", ip, mac)
	}
}

func TestSemaphoreBackpressureAndTimeout(t *testing.T) {
	m := NewManager()
	var active atomic.Int32
	var maxSeen atomic.Int32
	var wg sync.WaitGroup

	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
			defer cancel()
			if err := m.AcquireSlot(ctx); err != nil {
				return
			}
			cur := active.Add(1)
			for {
				prev := maxSeen.Load()
				if cur <= prev || maxSeen.CompareAndSwap(prev, cur) {
					break
				}
			}
			buf := m.pool.Get().([]byte)
			if len(buf) != HeaderBufSize {
				t.Errorf("unexpected pooled buffer size: %d", len(buf))
			}
			time.Sleep(15 * time.Millisecond)
			m.pool.Put(buf)
			active.Add(-1)
			m.ReleaseSlot()
		}()
	}
	wg.Wait()
	if maxSeen.Load() > MaxConcurrentProbes {
		t.Fatalf("semaphore exceeded max %d concurrent probes: got %d", MaxConcurrentProbes, maxSeen.Load())
	}
}
