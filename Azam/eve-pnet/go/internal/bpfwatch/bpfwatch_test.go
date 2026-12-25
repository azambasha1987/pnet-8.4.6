package bpfwatch

import (
	"testing"
)

func TestBPFExpressionSanitizer(t *testing.T) {
	valid, err := ValidateExpression("tcp port 179 and not arp")
	if err != nil || valid != "tcp port 179 and not arp" {
		t.Fatalf("expected valid BPF expression, got %q err=%v", valid, err)
	}
	for _, bad := range []string{"icmp; rm -rf /", "$(id)", "`whoami`", "icmp | cat"} {
		if _, err := ValidateExpression(bad); err == nil {
			t.Fatalf("expected rejection for %q", bad)
		}
	}
}

func TestParseTcpdumpDDD(t *testing.T) {
	sample := "2\n40 0 0 12\n6 0 0 262144\n"
	insns, err := ParseTcpdumpDDD(sample)
	if err != nil || len(insns) != 2 || insns[0].K != 12 {
		t.Fatalf("ParseTcpdumpDDD failed: %+v err=%v", insns, err)
	}
}
