// Test-only constructor for the pinned, otherwise unchanged OpenFace engine.
// It is copied into pkg/p2p by scripts/build_openface_conformance.py, never shipped
// in Sovereign or an upstream production binary. See README.md for provenance.
package p2p

import (
	"fmt"
	"net"
	"os"
	"time"

	"github.com/anacrolix/torrent"
	"github.com/anacrolix/torrent/storage"
	"golang.org/x/time/rate"
)

// NewConformanceEngine changes transport/discovery configuration only. Packing,
// file selection, checking, serving, and FetchFileWithTorrent remain upstream.
func NewConformanceEngine(dataDir string, seed bool, uploadRate int64) (*Engine, error) {
	if err := os.MkdirAll(dataDir, 0700); err != nil {
		return nil, err
	}
	cfg := torrent.NewDefaultClientConfig()
	cfg.DataDir = dataDir
	cfg.DefaultStorage = storage.NewFile(dataDir)
	cfg.ListenHost = func(string) string { return "127.0.0.1" }
	cfg.ListenPort = 0
	cfg.DisableIPv6 = true
	cfg.DisableUTP = true
	cfg.NoDHT = true
	cfg.NoDefaultPortForwarding = true
	cfg.DisablePEX = true
	cfg.DisableTrackers = true
	cfg.DisableWebseeds = true
	cfg.DisableWebtorrent = true
	cfg.Seed = seed
	// Plain peer-wire traffic lets the isolated test relay corrupt a real block.
	// This is a test transport profile, not a production encryption change.
	cfg.HeaderObfuscationPolicy = torrent.HeaderObfuscationPolicy{Preferred: false, RequirePreferred: true}
	cfg.NominalDialTimeout = 2 * time.Second
	cfg.MinDialTimeout = time.Second
	if uploadRate > 0 {
		burst := int(uploadRate)
		if burst < 256*1024 {
			burst = 256 * 1024
		}
		cfg.UploadRateLimiter = rate.NewLimiter(rate.Limit(uploadRate), burst)
	}
	client, err := torrent.NewClient(cfg)
	if err != nil {
		return nil, err
	}
	for _, address := range client.ListenAddrs() {
		host, _, err := net.SplitHostPort(address.String())
		if err != nil || !net.ParseIP(host).IsLoopback() {
			client.Close()
			return nil, fmt.Errorf("conformance listener is not loopback")
		}
	}
	if len(client.DhtServers()) != 0 {
		client.Close()
		return nil, fmt.Errorf("conformance client started DHT")
	}
	// Keep the v0.5 engine from adding its public tracker roster. The client
	// also disables all tracker requests, web seeds and peer discovery above.
	return &Engine{
		client: client, dataDir: dataDir, disableWebSeeds: true,
		replaceTrackers: []string{""},
	}, nil
}

// ConformanceAddress exposes the isolated listener without adding a production API.
func (e *Engine) ConformanceAddress() string {
	return e.client.ListenAddrs()[0].String()
}
