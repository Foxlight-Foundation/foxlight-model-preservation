// Isolated JSON-line driver for the pinned OpenFace packer and peer engine.
// Not a model downloader, installed runtime, public node, or production adapter.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"net/netip"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/anacrolix/torrent"
	"github.com/anacrolix/torrent/metainfo"
	"github.com/openface-ai/openface/pkg/catalog"
	"github.com/openface-ai/openface/pkg/p2p"
	"github.com/openface-ai/openface/pkg/torrentpack"
)

const revision = "74647592937bb662343e095d93c2b694445bafac"

type request struct {
	ID      string         `json:"id"`
	Action  string         `json:"action"`
	Torrent []byte         `json:"torrent,omitempty"`
	Seed    bool           `json:"seed,omitempty"`
	Peer    string         `json:"peer,omitempty"`
	Path    string         `json:"path,omitempty"`
	Target  string         `json:"target,omitempty"`
	Entry   *catalog.Entry `json:"entry,omitempty"`
	Seconds int            `json:"seconds,omitempty"`
}

func run() error {
	// OpenFace injects these trackers even after reading an untracked torrent.
	// Remove that mutable roster before any test pack or engine call.
	torrentpack.DefaultTrackers = nil
	if len(os.Args) < 2 {
		return fmt.Errorf("expected pack or node")
	}
	args := flag.NewFlagSet(os.Args[1], flag.ContinueOnError)
	directory := args.String("directory", "", "owned synthetic data directory")
	profile := args.String("profile", "", "canonical packing version for pack")
	name := args.String("name", "", "canonical archive root for pack")
	seed := args.Bool("seed", false, "serve existing synthetic files")
	uploadRate := args.Int64("upload-rate", 0, "payload bytes per second")
	if err := args.Parse(os.Args[2:]); err != nil {
		return err
	}
	if *directory == "" || args.NArg() != 0 || *uploadRate < 0 {
		return fmt.Errorf("invalid driver arguments")
	}
	if os.Args[1] == "pack" {
		if *name == "" || strings.ContainsAny(*name, "/\\") || *name == "." || *name == ".." {
			return fmt.Errorf("invalid archive name")
		}
		packed, err := torrentpack.PackDirectory(*directory, torrentpack.PackOptions{
			Name: *name, Profile: *profile, PieceLength: 256 * 1024, CreatedAt: time.Date(2026, 12, 12, 0, 0, 0, 0, time.UTC),
			// Upstream's outer envelope assumes a nonempty tracker list. Use
			// an inert loopback hint, then remove all hints without touching
			// the original raw info dictionary or its v1/v2 identities.
			Trackers: []string{"http://127.0.0.1:1/disabled"},
		})
		if err != nil {
			return err
		}
		mi, err := metainfo.Load(bytes.NewReader(packed.TorrentBytes))
		if err != nil {
			return err
		}
		mi.Announce, mi.AnnounceList, mi.UrlList = "", nil, nil
		var isolated bytes.Buffer
		if err := mi.Write(&isolated); err != nil {
			return err
		}
		packed.TorrentBytes = isolated.Bytes()
		return json.NewEncoder(os.Stdout).Encode(packed)
	}
	if os.Args[1] != "node" {
		return fmt.Errorf("unknown driver mode")
	}
	engine, err := p2p.NewConformanceEngine(*directory, *seed, *uploadRate)
	if err != nil {
		return err
	}
	var output sync.Mutex
	write := func(value any) {
		output.Lock()
		defer output.Unlock()
		if err := json.NewEncoder(os.Stdout).Encode(value); err != nil {
			// The parent closed its lifetime/output pipe. Do not keep a node alive.
			os.Exit(1)
		}
	}
	address := netip.MustParseAddrPort(engine.ConformanceAddress())
	write(map[string]any{"type": "ready", "revision": revision, "port": address.Port(), "loopback_only": true, "discovery": false, "webseeds": false})
	var active *torrent.Torrent
	var activeRaw []byte
	var calls sync.Mutex
	cancels := map[string]context.CancelFunc{}
	var workers sync.WaitGroup
	defer func() {
		calls.Lock()
		for _, cancel := range cancels {
			cancel()
		}
		calls.Unlock()
		engine.Close()
		workers.Wait()
	}()
	response := func(id string, value any, err error) {
		if err != nil {
			write(map[string]any{"id": id, "error": err.Error()})
		} else {
			write(map[string]any{"id": id, "result": value})
		}
	}
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 64*1024), 16*1024*1024)
	for scanner.Scan() {
		var req request
		decoder := json.NewDecoder(bytes.NewReader(scanner.Bytes()))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&req); err != nil || req.ID == "" {
			return fmt.Errorf("invalid driver request")
		}
		switch req.Action {
		case "add":
			if active != nil {
				response(req.ID, nil, fmt.Errorf("drop the current archive first"))
				continue
			}
			mi, err := metainfo.Load(bytes.NewReader(req.Torrent))
			if err != nil || mi.Announce != "" || len(mi.AnnounceList) != 0 || len(mi.UrlList) != 0 {
				response(req.ID, nil, fmt.Errorf("driver refuses hinted network destinations"))
				continue
			}
			if req.Seed {
				active, err = engine.SeedExistingLocal(req.Torrent)
			} else {
				active, err = engine.AddTorrentBytes(req.Torrent)
				if err == nil {
					for _, file := range active.Files() {
						file.SetPriority(torrent.PiecePriorityNone)
					}
				}
			}
			activeRaw = req.Torrent
			response(req.ID, true, err)
		case "connect":
			peer, err := netip.ParseAddrPort(req.Peer)
			if active == nil || err != nil || !peer.Addr().IsLoopback() || peer.Port() == 0 {
				response(req.ID, nil, fmt.Errorf("driver permits literal loopback peers only"))
				continue
			}
			active.AddPeers([]torrent.PeerInfo{{Addr: torrent.StringAddr(req.Peer)}})
			response(req.ID, true, nil)
		case "fetch":
			if active == nil || req.Entry == nil || req.Seconds < 1 || req.Seconds > 60 || req.Path == "" || req.Target == "" {
				response(req.ID, nil, fmt.Errorf("invalid bounded fetch"))
				continue
			}
			ctx, cancel := context.WithTimeout(context.Background(), time.Duration(req.Seconds)*time.Second)
			calls.Lock()
			if _, exists := cancels[req.ID]; exists {
				calls.Unlock()
				cancel()
				return fmt.Errorf("duplicate fetch id")
			}
			cancels[req.ID] = cancel
			calls.Unlock()
			raw := append([]byte(nil), activeRaw...)
			workers.Add(1)
			go func(req request) {
				defer workers.Done()
				defer cancel()
				err := engine.FetchFileWithTorrent(ctx, req.Entry, raw, req.Path, filepath.Clean(req.Target))
				response(req.ID, true, err)
				calls.Lock()
				delete(cancels, req.ID)
				calls.Unlock()
			}(req)
		case "cancel":
			calls.Lock()
			cancel := cancels[req.Target]
			if cancel != nil {
				cancel()
			}
			calls.Unlock()
			response(req.ID, cancel != nil, nil)
		case "stats":
			stats := engine.Stats()
			completed := int64(0)
			if active != nil {
				completed = active.BytesCompleted()
			}
			response(req.ID, map[string]any{"read": stats.BytesRead, "written": stats.BytesWritten, "peers": stats.ConnectedPeers, "completed": completed}, nil)
		case "drop":
			if active != nil {
				engine.DropArchive("", active.InfoHash().HexString(), active.Name())
				active = nil
				activeRaw = nil
			}
			response(req.ID, true, nil)
		case "close":
			response(req.ID, "closing", nil)
			return nil
		default:
			response(req.ID, nil, fmt.Errorf("unknown action %s", strconv.Quote(req.Action)))
		}
	}
	return scanner.Err()
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
