//go:build !linux

package linkprobe

import "context"

func readHostState(iface string) (mtu int, carrier *bool, arpIP, arpMAC string) {
	return 0, nil, "", ""
}

func probeRawFrames(ctx context.Context, iface string, buf []byte) ([]FrameInfo, error) {
	<-ctx.Done()
	return nil, ctx.Err()
}
