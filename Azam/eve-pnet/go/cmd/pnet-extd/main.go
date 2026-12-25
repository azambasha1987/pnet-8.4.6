package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/bpfwatch"
	"eve-pnet/internal/common"
	"eve-pnet/internal/configsets"
	"eve-pnet/internal/dockerext"
	"eve-pnet/internal/firstmac"
	"eve-pnet/internal/linkprobe"
	"eve-pnet/internal/logicalmap"
	"eve-pnet/internal/netadmin"
	"eve-pnet/internal/proxy"
)

type tlsReloader struct {
	certPath string
	keyPath  string
	mu       sync.RWMutex
	cert     *tls.Certificate
	modTime  time.Time
}

func (r *tlsReloader) getCertificate(_ *tls.ClientHelloInfo) (*tls.Certificate, error) {
	st, err := os.Stat(r.certPath)
	r.mu.RLock()
	if r.cert != nil && err == nil && !st.ModTime().After(r.modTime) {
		c := r.cert
		r.mu.RUnlock()
		return c, nil
	}
	r.mu.RUnlock()

	pair, err := tls.LoadX509KeyPair(r.certPath, r.keyPath)
	if err != nil {
		r.mu.RLock()
		c := r.cert
		r.mu.RUnlock()
		if c != nil {
			return c, nil
		}
		return nil, err
	}
	r.mu.Lock()
	r.cert = &pair
	if st != nil {
		r.modTime = st.ModTime()
	}
	r.mu.Unlock()
	return &pair, nil
}

type server struct {
	auth     *auth.Client
	cfgSets  *configsets.Store
	logMap   *logicalmap.Store
	firstMAC *firstmac.Store
	bpfMgr   *bpfwatch.Manager
	linkMgr  *linkprobe.Manager
	docker   *dockerext.Client
	proxy    *proxy.Handler
	uiDir    string
	extctl   string
}

func envOrDefault(k, def string) string {
	if v := strings.TrimSpace(os.Getenv(k)); v != "" {
		return v
	}
	return def
}

func envOrPresent(k, def string) string {
	if v, ok := os.LookupEnv(k); ok {
		return strings.TrimSpace(v)
	}
	return def
}

func main() {
	// Strict memory budget: GOMEMLIMIT=16MiB & GOGC=25 unless overridden by environment.
	if os.Getenv("GOMEMLIMIT") == "" {
		debug.SetMemoryLimit(16 << 20)
	}
	if os.Getenv("GOGC") == "" {
		debug.SetGCPercent(25)
	}

	var (
		listenAddr   = flag.String("listen", envOrDefault("EVE_PNET_LISTEN", ":443"), "HTTPS or HTTP listen address")
		httpRedirect = flag.String("http-redirect", envOrPresent("EVE_PNET_HTTP_REDIRECT", ":80"), "HTTP->HTTPS redirect address (empty to disable)")
		upstream     = flag.String("upstream", envOrDefault("EVE_PNET_UPSTREAM", "http://127.0.0.1:8024"), "Upstream pnetlab-webd URL")
		tlsCert      = flag.String("tls-cert", "/etc/pnetlab/tls/pnetlab.crt", "TLS certificate path")
		tlsKey       = flag.String("tls-key", "/etc/pnetlab/tls/pnetlab.key", "TLS key path")
		noTLS        = flag.Bool("no-tls", os.Getenv("EVE_PNET_NO_TLS") == "1", "Serve plain HTTP (used behind Apache reverse proxy)")
		uiDir        = flag.String("ui-dir", "/opt/unetlab/html/ext", "Same-origin /ext/ UI modules directory")
		extctlPath   = flag.String("extctl", "/usr/local/sbin/pnet-extctl", "Path to privileged pnet-extctl CLI")
	)
	flag.Parse()

	ac := auth.NewClient(*upstream, "")
	prx, err := proxy.New(*upstream, ac)
	if err != nil {
		log.Fatalf("proxy init failed: %v", err)
	}

	srv := &server{
		auth:     ac,
		cfgSets:  configsets.NewStore("", ac),
		logMap:   logicalmap.NewStore(""),
		firstMAC: firstmac.NewStore(""),
		bpfMgr:   bpfwatch.NewManager(),
		linkMgr:  linkprobe.NewManager(),
		docker:   dockerext.NewClient(""),
		proxy:    prx,
		uiDir:    *uiDir,
		extctl:   *extctlPath,
	}

	mux := http.NewServeMux()
	srv.registerRoutes(mux)

	httpSrv := &http.Server{
		Addr:              *listenAddr,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       120 * time.Second,
	}

	var redirSrv *http.Server
	if !*noTLS && *httpRedirect != "" {
		redirSrv = &http.Server{
			Addr: *httpRedirect,
			Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				host := r.Host
				if h, _, err := net.SplitHostPort(host); err == nil {
					host = h
				}
				target := "https://" + host + r.URL.RequestURI()
				http.Redirect(w, r, target, http.StatusMovedPermanently)
			}),
			ReadHeaderTimeout: 5 * time.Second,
		}
		go func() {
			if rerr := redirSrv.ListenAndServe(); rerr != nil && rerr != http.ErrServerClosed {
				log.Printf("http redirect listener stopped: %v", rerr)
			}
		}()
	}

	errCh := make(chan error, 1)
	if *noTLS {
		log.Printf("pnet-extd listening plain HTTP on %s -> %s", *listenAddr, *upstream)
		go func() { errCh <- httpSrv.ListenAndServe() }()
	} else {
		reloader := &tlsReloader{certPath: *tlsCert, keyPath: *tlsKey}
		if _, gerr := reloader.getCertificate(nil); gerr != nil {
			log.Fatalf("load TLS cert/key (%s / %s) failed: %v", *tlsCert, *tlsKey, gerr)
		}
		httpSrv.TLSConfig = &tls.Config{
			MinVersion:     tls.VersionTLS12,
			GetCertificate: reloader.getCertificate,
		}
		log.Printf("pnet-extd listening HTTPS on %s -> %s", *listenAddr, *upstream)
		go func() { errCh <- httpSrv.ListenAndServeTLS("", "") }()
	}

	sigCh := make(chan os.Signal, 2)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	for {
		select {
		case sig := <-sigCh:
			if sig == syscall.SIGHUP {
				log.Printf("pnet-extd received SIGHUP; TLS certs reload dynamically on next handshake")
				continue
			}
			log.Printf("pnet-extd shutting down on %s", sig)
			srv.bpfMgr.CloseAll()
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			if redirSrv != nil {
				_ = redirSrv.Shutdown(ctx)
			}
			_ = httpSrv.Shutdown(ctx)
			cancel()
			return
		case lerr := <-errCh:
			srv.bpfMgr.CloseAll()
			if lerr != nil && lerr != http.ErrServerClosed {
				log.Fatalf("listener failed: %v", lerr)
			}
			return
		}
	}
}

func (s *server) registerRoutes(mux *http.ServeMux) {
	// Static same-origin UI modules (/ext/...)
	fs := http.StripPrefix("/ext/", http.FileServer(http.Dir(s.uiDir)))
	mux.Handle("/ext/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-cache")
		fs.ServeHTTP(w, r)
	}))

	mux.HandleFunc("/api/ext/health", func(w http.ResponseWriter, r *http.Request) {
		common.WriteOK(w, "pnet-extd healthy", map[string]any{
			"pid":     os.Getpid(),
			"version": "1.0.0",
		})
	})

	// GAP-01 Config Sets
	mux.HandleFunc("/api/ext/configsets", s.handleConfigSetsList)
	mux.HandleFunc("/api/ext/configsets/", s.handleConfigSetsAction)

	// GAP-02 Forced Console Policy
	mux.HandleFunc("/api/ext/users/console-policy", s.handleConsolePolicy)

	// GAP-03 Logical Topology Diagrams
	mux.HandleFunc("/api/ext/logicalmap/image", s.handleLogicalMapImage)
	mux.HandleFunc("/api/ext/logicalmap", s.handleLogicalMap)
	mux.HandleFunc("/api/ext/logicalmap/", s.handleLogicalMapAction)

	// GAP-04 First / Multi-NIC MAC
	mux.HandleFunc("/api/ext/firstmac/generate", s.handleFirstMACGenerate)
	mux.HandleFunc("/api/ext/firstmac", s.handleFirstMACGet)
	mux.HandleFunc("/api/ext/firstmac/", s.handleFirstMACAction)

	// GAP-05 Kernel cBPF Filters
	mux.HandleFunc("/api/ext/bpf/poll", s.handleBPFPoll)
	mux.HandleFunc("/api/ext/bpf/start", s.handleBPFStart)
	mux.HandleFunc("/api/ext/bpf/stop", s.handleBPFStop)

	// GAP-06 Internal Subnets
	mux.HandleFunc("/api/ext/subnets", s.handleSubnetsGet)
	mux.HandleFunc("/api/ext/subnets/", s.handleSubnetsAction)

	// GAP-07 Management IPv6
	mux.HandleFunc("/api/ext/ipv6", s.handleIPv6Get)
	mux.HandleFunc("/api/ext/ipv6/", s.handleIPv6Action)

	// GAP-08 / GAP-09 Docker Extensions
	mux.HandleFunc("/api/ext/docker/", s.handleDockerAction)

	// GAP-11 User Custom Syntax Triggers
	mux.HandleFunc("/api/ext/syntax-profiles", s.handleSyntaxProfiles)

	// Compact 4E-4 Link Hover HUD On-Demand Probe
	mux.HandleFunc("/api/ext/link-info", s.handleLinkInfo)

	// All other traffic falls cleanly through to pnetlab-webd with zero-overhead lab lifecycle hooks.
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		var destroyLabID string
		if r.Method == http.MethodPost {
			switch r.URL.Path {
			case "/api/labs/session/nodes/start":
				s.maybeSyncLabFirstMAC(r, false)
			case "/api/labs/session/factory/destroy":
				if sess, err := s.auth.FetchLabSession(r); err == nil && sess != nil && common.ValidUUID(sess.ID) {
					destroyLabID = sess.ID
				}
			}
		}
		s.proxy.ServeHTTP(w, r)
		if destroyLabID != "" {
			s.bpfMgr.Stop(destroyLabID, "")
		} else if r.Method == http.MethodPost && r.URL.Path == "/api/labs/session/factory/create" {
			s.maybeSyncLabFirstMAC(r, true)
		}
	})
}

func (s *server) requireUser(w http.ResponseWriter, r *http.Request) (*auth.UserInfo, bool) {
	u, err := s.auth.Authenticate(r)
	if err != nil || u == nil {
		common.WriteErr(w, http.StatusUnauthorized, "authentication required")
		return nil, false
	}
	return u, true
}

func (s *server) requireAdmin(w http.ResponseWriter, r *http.Request) (*auth.UserInfo, bool) {
	u, ok := s.requireUser(w, r)
	if !ok {
		return nil, false
	}
	if !auth.IsAdmin(u) {
		common.WriteErr(w, http.StatusForbidden, "administrator privileges required")
		return nil, false
	}
	return u, true
}

func (s *server) requireUnlockedLabEdit(w http.ResponseWriter, r *http.Request, allowReadonly bool) (*auth.UserInfo, *auth.LabSession, bool) {
	u, ok := s.requireUser(w, r)
	if !ok {
		return nil, nil, false
	}
	sess, err := s.auth.FetchLabSession(r)
	if err != nil || sess == nil || !common.ValidUUID(sess.ID) {
		common.WriteErr(w, http.StatusBadRequest, "no active lab session")
		return nil, nil, false
	}
	if !allowReadonly {
		if !s.auth.CanEditSession(r, u) {
			common.WriteErr(w, http.StatusForbidden, "lab edit permission required")
			return nil, nil, false
		}
		if sess.Lock != 0 {
			common.WriteErr(w, http.StatusForbidden, "lab is locked")
			return nil, nil, false
		}
	}
	return u, sess, true
}

// --- GAP-01: Multi-Config Sets ---

func (s *server) handleConfigSetsList(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	res, err := s.cfgSets.List(sess.ID)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	common.WriteOK(w, "config sets", res)
}

func (s *server) handleConfigSetsAction(w http.ResponseWriter, r *http.Request) {
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/configsets/")
	_, sess, ok := s.requireUnlockedLabEdit(w, r, action == "diff" || action == "export_pack")
	if !ok {
		return
	}
	switch action {
	case "create", "snapshot":
		var req struct {
			Name          string `json:"name"`
			SeedFromLive  bool   `json:"seed_from_live"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		var seeds map[string]string
		if req.SeedFromLive || action == "snapshot" {
			seeds, _ = s.cfgSets.FetchSessionConfigs(r)
		}
		if err := s.cfgSets.CreateSet(sess.ID, req.Name, seeds); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "config set created", map[string]any{"name": req.Name, "node_count": len(seeds)})

	case "rename":
		var req struct {
			OldName string `json:"old_name"`
			NewName string `json:"new_name"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		if err := s.cfgSets.RenameSet(sess.ID, req.OldName, req.NewName); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "config set renamed", req)

	case "delete":
		var req struct {
			Name string `json:"name"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		if err := s.cfgSets.DeleteSet(sess.ID, req.Name); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "config set deleted", req.Name)

	case "node_set":
		var req struct {
			NodeID  string `json:"node_id"`
			SetName string `json:"set_name"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		if err := s.cfgSets.SetNodeAssignment(sess.ID, req.NodeID, req.SetName); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "node config set updated", req)

	case "timeout":
		var req struct {
			Timeout int `json:"timeout"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		if err := s.cfgSets.SetScriptTimeout(sess.ID, req.Timeout); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		// Propagate script_timeout directly into active lab nodes so PNETLab honors it on next boot/export.
		updatedNodes := 0
		if nodes, nerr := s.cfgSets.FetchSessionNodes(r); nerr == nil {
			for nid := range nodes {
				code, _, perr := s.auth.PostUpstreamJSON(r, "/api/labs/session/nodes/edit", map[string]any{
					"id":             nid,
					"script_timeout": req.Timeout,
				})
				if perr == nil && code < 300 {
					updatedNodes++
				}
			}
		}
		common.WriteOK(w, "config script timeout updated", map[string]any{"timeout": req.Timeout, "updated_nodes": updatedNodes})

	case "apply", "tag_apply", "reset":
		var req struct {
			Name     string   `json:"name"`
			Tag      string   `json:"tag"`
			NodeIDs  []string `json:"node_ids"`
			Rollback bool     `json:"rollback_pre_apply"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil && !errorsIsEOF(err) {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		liveCfgs, _ := s.cfgSets.FetchSessionConfigs(r)
		if action != "reset" {
			_ = s.cfgSets.SnapshotConfigs(sess.ID, "_pre_apply", liveCfgs)
		}
		targetCfgs := make(map[string]string)
		if action == "reset" {
			var err error
			targetCfgs, err = s.cfgSets.ReadSetConfigs(sess.ID, "_pre_apply")
			if err != nil {
				common.WriteErr(w, http.StatusBadRequest, err.Error())
				return
			}
		} else {
			if req.Name != "" {
				setCfgs, err := s.cfgSets.ReadSetConfigs(sess.ID, req.Name)
				if err != nil {
					common.WriteErr(w, http.StatusBadRequest, err.Error())
					return
				}
				for nid, cfg := range setCfgs {
					targetCfgs[nid] = cfg
				}
			} else {
				listData, err := s.cfgSets.List(sess.ID)
				if err != nil {
					common.WriteErr(w, http.StatusBadRequest, err.Error())
					return
				}
				if manifest, ok := listData["manifest"].(configsets.Manifest); ok {
					baseCfgs, _ := s.cfgSets.ReadSetConfigs(sess.ID, manifest.ActiveSet)
					for nid, cfg := range baseCfgs {
						targetCfgs[nid] = cfg
					}
					for nid, nodeSet := range manifest.PerNodeSet {
						if nodeCfgs, cerr := s.cfgSets.ReadSetConfigs(sess.ID, nodeSet); cerr == nil {
							if cfg, exists := nodeCfgs[nid]; exists {
								targetCfgs[nid] = cfg
							}
						}
					}
				}
			}
		}
		nodes, _ := s.cfgSets.FetchSessionNodes(r)
		filterSet := make(map[string]bool)
		for _, id := range req.NodeIDs {
			filterSet[id] = true
		}

		applied := make([]string, 0)
		for nid, cfg := range targetCfgs {
			if len(filterSet) > 0 && !filterSet[nid] {
				continue
			}
			if action == "tag_apply" && req.Tag != "" {
				n, exists := nodes[nid]
				if !exists || !configsets.MatchTag(n, req.Tag) {
					continue
				}
			}
			code, _, perr := s.auth.PostUpstreamJSON(r, "/api/labs/session/configs/edit", map[string]any{
				"id":   nid,
				"data": cfg,
			})
			if perr == nil && code < 300 {
				applied = append(applied, nid)
			}
		}
		common.WriteOK(w, fmt.Sprintf("applied %d node configs (0 MB RAM startup slot)", len(applied)), map[string]any{
			"applied_nodes": applied,
			"set":           req.Name,
		})

	case "live_push":
		var req struct {
			Name      string   `json:"name"`
			Tag       string   `json:"tag"`
			NodeIDs   []string `json:"node_ids"`
			SaveNVRAM bool     `json:"save_nvram"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		targetCfgs, err := s.cfgSets.ReadSetConfigs(sess.ID, req.Name)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		nodes, err := s.cfgSets.FetchSessionNodes(r)
		if err != nil {
			common.WriteErr(w, http.StatusBadGateway, err.Error())
			return
		}
		filterSet := make(map[string]bool)
		for _, id := range req.NodeIDs {
			filterSet[id] = true
		}
		targets := make([]configsets.NodeSummary, 0)
		for _, n := range nodes {
			if n.Status == 0 {
				continue
			}
			nid := string(n.ID)
			if len(filterSet) > 0 && !filterSet[nid] {
				continue
			}
			if req.Tag != "" && !configsets.MatchTag(n, req.Tag) {
				continue
			}
			targets = append(targets, n)
		}
		results := configsets.PushLiveTelnet(r.Context(), targets, targetCfgs, req.SaveNVRAM)
		common.WriteOK(w, "live telnet push complete (2-worker capped)", results)

	case "diff":
		var req struct {
			LeftSet  string `json:"left_set"`
			RightSet string `json:"right_set"` // optional; empty compares against live startup configs
			NodeID   string `json:"node_id"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		if !common.ValidNodeID(req.NodeID) {
			common.WriteErr(w, http.StatusBadRequest, "invalid node_id")
			return
		}
		leftMap, err := s.cfgSets.ReadSetConfigs(sess.ID, req.LeftSet)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		var rightText string
		if req.RightSet == "" || req.RightSet == "_live" {
			liveMap, _ := s.cfgSets.FetchSessionConfigs(r)
			rightText = liveMap[req.NodeID]
		} else {
			rightMap, err := s.cfgSets.ReadSetConfigs(sess.ID, req.RightSet)
			if err != nil {
				common.WriteErr(w, http.StatusBadRequest, err.Error())
				return
			}
			rightText = rightMap[req.NodeID]
		}
		diff := configsets.DiffConfigs(leftMap[req.NodeID], rightText)
		common.WriteOK(w, "config diff computed", diff)

	case "export_pack":
		name := strings.TrimSpace(r.URL.Query().Get("name"))
		if !common.ValidSafeName(name) {
			common.WriteErr(w, http.StatusBadRequest, "invalid or missing ?name= parameter")
			return
		}
		nodes, _ := s.cfgSets.FetchSessionNodes(r)
		zbytes, err := s.cfgSets.ExportPackZip(sess.ID, name, nodes)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		w.Header().Set("Content-Type", "application/zip")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s-configs.zip"`, name))
		_, _ = w.Write(zbytes)

	case "import_pack":
		setName := r.URL.Query().Get("name")
		raw, err := io.ReadAll(io.LimitReader(r.Body, 8<<20))
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, "read zip failed")
			return
		}
		nodes, _ := s.cfgSets.FetchSessionNodes(r)
		warnings, err := s.cfgSets.ImportPackZip(sess.ID, setName, raw, nodes)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "config pack imported", map[string]any{"warnings": warnings})

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown configsets action")
	}
}

func errorsIsEOF(err error) bool {
	return err == io.EOF
}

// --- GAP-02: Forced Console Policy ---

func (s *server) handleConsolePolicy(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodGet {
		u, ok := s.requireUser(w, r)
		if !ok {
			return
		}
		if auth.IsAdmin(u) && r.URL.Query().Get("all") == "1" {
			common.WriteOK(w, "all console policies", s.auth.Policies.Snapshot())
			return
		}
		common.WriteOK(w, "effective console policy", s.auth.Policies.EffectivePolicy(u.Username, u.Role))
		return
	}

	admin, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	var req struct {
		Scope     string               `json:"scope"`  // "user" | "role"
		Target    string               `json:"target"` // username or role name
		Default   auth.Mode            `json:"default"`
		Protocols map[string]auth.Mode `json:"protocols"`
	}
	if err := common.DecodeJSONBody(r, &req); err != nil {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	err := s.auth.Policies.SetPolicy(req.Scope, req.Target, auth.ConsolePolicyEntry{
		Default:   req.Default,
		Protocols: req.Protocols,
	}, admin.Username)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	common.WriteOK(w, "console policy saved", s.auth.Policies.Snapshot())
}

// --- GAP-03: Logical Topology Diagrams ---

func (s *server) handleLogicalMap(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	doc, err := s.logMap.Get(sess.ID)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	common.WriteOK(w, "logical diagrams", doc)
}

func (s *server) handleLogicalMapImage(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	tabID := r.URL.Query().Get("tab_id")
	b, ctype, err := s.logMap.ReadImage(sess.ID, tabID)
	if err != nil {
		common.WriteErr(w, http.StatusNotFound, err.Error())
		return
	}
	w.Header().Set("Content-Type", ctype)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "no-cache")
	_, _ = w.Write(b)
}

func (s *server) handleLogicalMapAction(w http.ResponseWriter, r *http.Request) {
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/logicalmap/")
	_, sess, ok := s.requireUnlockedLabEdit(w, r, false)
	if !ok {
		return
	}
	switch action {
	case "upload":
		tabID := r.URL.Query().Get("tab_id")
		title := r.URL.Query().Get("title")
		raw, err := io.ReadAll(io.LimitReader(r.Body, logicalmap.MaxImageBytes+1))
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, "failed reading diagram upload")
			return
		}
		tab, err := s.logMap.SaveTabImage(sess.ID, tabID, title, raw)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "logical diagram saved", tab)

	case "hotspots":
		var req struct {
			TabID    string               `json:"tab_id"`
			Title    string               `json:"title"`
			Hotspots []logicalmap.Hotspot `json:"hotspots"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid hotspots payload")
			return
		}
		doc, err := s.logMap.SaveHotspots(sess.ID, req.TabID, req.Title, req.Hotspots)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "hotspots saved", doc)

	case "delete_tab":
		var req struct {
			TabID string `json:"tab_id"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid body")
			return
		}
		if err := s.logMap.DeleteTab(sess.ID, req.TabID); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "diagram tab deleted", req.TabID)

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown logicalmap action")
	}
}

// --- GAP-04: Custom NIC MAC Pinning ---

func (s *server) handleFirstMACGenerate(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	vendor := r.URL.Query().Get("vendor")
	common.WriteOK(w, "generated unicast MAC", map[string]string{
		"mac":    firstmac.GenerateVendorMAC(vendor),
		"vendor": vendor,
	})
}

func (s *server) handleFirstMACGet(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	doc, err := s.firstMAC.GetLab(sess.ID)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	common.WriteOK(w, "lab pinned MACs", doc)
}

func (s *server) refreshFirstMACSession(r *http.Request, sess *auth.LabSession) {
	if sess == nil || sess.Session <= 0 {
		return
	}
	doc, err := s.firstMAC.GetLab(sess.ID)
	if err != nil {
		return
	}
	sessMap := make(map[string]firstmac.NodeMACs)
	if len(doc.Nodes) > 0 {
		nodes, err := s.cfgSets.FetchSessionNodes(r)
		if err != nil {
			return
		}
		for nid, macs := range doc.Nodes {
			n, ok := nodes[nid]
			if !ok {
				continue
			}
			if n.Session > 0 {
				sessMap[strconv.Itoa(n.Session)] = macs
			}
			if n.UUID != "" {
				sessMap[strings.ToLower(strings.TrimSpace(n.UUID))] = macs
			}
		}
	}
	_ = s.firstMAC.WriteSessionMap(strconv.Itoa(sess.Session), sessMap)
}

func (s *server) onlineSatelliteIPs(r *http.Request) []string {
	type clusterSat struct {
		HostIP     string `json:"host_ip"`
		HostStatus int    `json:"host_status"`
	}
	type clusterResp struct {
		Satellites []clusterSat `json:"satellites"`
	}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, "http://127.0.0.1:8024/cluster/api.php?action=status", nil)
	if err != nil {
		return nil
	}
	if ck := r.Header.Get("Cookie"); ck != "" {
		req.Header.Set("Cookie", ck)
	}
	cl := &http.Client{Timeout: 2 * time.Second}
	resp, err := cl.Do(req)
	if err != nil {
		return nil
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil
	}
	var cr clusterResp
	if err := json.NewDecoder(io.LimitReader(resp.Body, 128<<10)).Decode(&cr); err != nil {
		return nil
	}
	out := make([]string, 0, len(cr.Satellites))
	for _, sat := range cr.Satellites {
		if sat.HostStatus == 1 && strings.TrimSpace(sat.HostIP) != "" {
			out = append(out, strings.TrimSpace(sat.HostIP))
		}
	}
	return out
}

func (s *server) maybeSyncLabFirstMAC(r *http.Request, afterOpen bool) {
	sess, err := s.auth.FetchLabSession(r)
	if err != nil || sess == nil || !common.ValidUUID(sess.ID) || sess.Session <= 0 {
		return
	}
	if !s.firstMAC.HasLab(sess.ID) {
		return
	}
	s.refreshFirstMACSession(r, sess)
	if sats := s.onlineSatelliteIPs(r); len(sats) > 0 {
		args := []string{"mac", "sync", sess.ID, strings.Join(sats, ","), strconv.Itoa(sess.Session)}
		if afterOpen {
			go func() {
				ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
				defer cancel()
				_ = exec.CommandContext(ctx, s.extctl, args...).Run()
			}()
		} else {
			_ = exec.CommandContext(r.Context(), s.extctl, args...).Run()
		}
	}
}

func (s *server) handleFirstMACAction(w http.ResponseWriter, r *http.Request) {
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/firstmac/")
	_, sess, ok := s.requireUnlockedLabEdit(w, r, false)
	if !ok {
		return
	}
	switch action {
	case "set":
		var req struct {
			NodeID     string            `json:"node_id"`
			FirstMAC   string            `json:"first_mac"`
			Interfaces map[string]string `json:"interfaces"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid request body")
			return
		}
		doc, err := s.firstMAC.SetNode(sess.ID, req.NodeID, req.FirstMAC, req.Interfaces)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		s.refreshFirstMACSession(r, sess)
		common.WriteOK(w, "custom NIC MACs saved", doc)

	case "sync":
		var req struct {
			Satellites []string `json:"satellites"`
		}
		_ = common.DecodeJSONBody(r, &req)
		s.refreshFirstMACSession(r, sess)
		args := []string{"mac", "sync", sess.ID, strings.Join(req.Satellites, ",")}
		if sess.Session > 0 {
			args = append(args, strconv.Itoa(sess.Session))
		}
		out, err := exec.CommandContext(r.Context(), s.extctl, args...).CombinedOutput()
		if err != nil {
			common.WriteErr(w, http.StatusBadGateway, strings.TrimSpace(string(out)))
			return
		}
		common.WriteOK(w, "synced custom MAC map to satellites", strings.TrimSpace(string(out)))

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown firstmac action")
	}
}

// --- GAP-05: Kernel cBPF Traffic Filters ---

func (s *server) handleBPFPoll(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	items := s.bpfMgr.PollLab(sess.ID)
	common.WriteOK(w, "bpf statistics", items)
}

func (s *server) handleBPFStart(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, false)
	if !ok {
		return
	}
	var req struct {
		Interface  string `json:"interface"`
		LinkKey    string `json:"link_key"`
		Expression string `json:"expression"`
		Color      string `json:"color"`
		TimeoutMs  int    `json:"timeout_ms"`
	}
	if err := common.DecodeJSONBody(r, &req); err != nil {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	af, err := s.bpfMgr.Start(r.Context(), sess.ID, req.LinkKey, req.Interface, req.Expression, req.Color, req.TimeoutMs)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	common.WriteOK(w, "kernel BPF filter attached", af)
}

func (s *server) handleBPFStop(w http.ResponseWriter, r *http.Request) {
	_, sess, ok := s.requireUnlockedLabEdit(w, r, false)
	if !ok {
		return
	}
	var req struct {
		ID string `json:"id"`
	}
	_ = common.DecodeJSONBody(r, &req)
	closed := s.bpfMgr.Stop(sess.ID, req.ID)
	common.WriteOK(w, "kernel BPF filter stopped", map[string]int{"closed": closed})
}

// --- GAP-06: Internal Subnets & Collision Scan ---

func (s *server) handleSubnetsGet(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	st := netadmin.LoadState("")
	routes := netadmin.DiscoverHostRoutes(r.Context(), "", st.Subnets.SatelliteIPs)
	common.WriteOK(w, "internal subnets state", map[string]any{
		"subnets": st.Subnets,
		"routes":  routes,
	})
}

func (s *server) handleSubnetsAction(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/subnets/")
	switch action {
	case "check":
		var req struct {
			CIDR   string `json:"cidr"`
			Ignore string `json:"ignore"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid body")
			return
		}
		st := netadmin.LoadState("")
		routes := netadmin.DiscoverHostRoutes(r.Context(), "", st.Subnets.SatelliteIPs)
		res, err := netadmin.CheckCollisions(req.CIDR, routes, req.Ignore)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "collision scan result", res)

	case "apply", "confirm":
		raw, _ := io.ReadAll(io.LimitReader(r.Body, 64<<10))
		cmd := exec.CommandContext(r.Context(), s.extctl, "net", "subnets-"+action)
		cmd.Stdin = strings.NewReader(string(raw))
		out, err := cmd.CombinedOutput()
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, strings.TrimSpace(string(out)))
			return
		}
		var parsed any
		_ = json.Unmarshal(out, &parsed)
		if parsed == nil {
			parsed = strings.TrimSpace(string(out))
		}
		common.WriteOK(w, "subnets "+action+" complete", parsed)

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown subnets action")
	}
}

// --- GAP-07: IPv6 Management Interface ---

func (s *server) handleIPv6Get(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	common.WriteOK(w, "ipv6 management state", netadmin.LiveIPv6Status(r.Context()))
}

func (s *server) handleIPv6Action(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/ipv6/")
	switch action {
	case "apply", "confirm":
		raw, _ := io.ReadAll(io.LimitReader(r.Body, 64<<10))
		cmd := exec.CommandContext(r.Context(), s.extctl, "net", "ipv6-"+action)
		cmd.Stdin = strings.NewReader(string(raw))
		out, err := cmd.CombinedOutput()
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, strings.TrimSpace(string(out)))
			return
		}
		var parsed any
		_ = json.Unmarshal(out, &parsed)
		if parsed == nil {
			parsed = strings.TrimSpace(string(out))
		}
		common.WriteOK(w, "ipv6 "+action+" complete", parsed)

	case "tls-san":
		var req struct {
			Addresses []string `json:"addresses"`
		}
		_ = common.DecodeJSONBody(r, &req)
		out, err := exec.CommandContext(r.Context(), s.extctl, "net", "ipv6-tls-san", strings.Join(req.Addresses, ",")).CombinedOutput()
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, strings.TrimSpace(string(out)))
			return
		}
		common.WriteOK(w, "updated HTTPS certificate SANs cleanly", strings.TrimSpace(string(out)))

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown ipv6 action")
	}
}

// --- GAP-08 / GAP-09: Docker Extensions ---

func (s *server) handleDockerAction(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	action := strings.TrimPrefix(r.URL.Path, "/api/ext/docker/")
	switch action {
	case "images":
		imgs, err := s.docker.ListImages(r.Context())
		if err != nil {
			common.WriteErr(w, http.StatusBadGateway, err.Error())
			return
		}
		common.WriteOK(w, "docker images", imgs)

	case "containers":
		ctrs, err := s.docker.ListContainers(r.Context())
		if err != nil {
			common.WriteErr(w, http.StatusBadGateway, err.Error())
			return
		}
		common.WriteOK(w, "docker containers", ctrs)

	case "commit":
		var req struct {
			Container string `json:"container"`
			Repo      string `json:"repo"`
			Tag       string `json:"tag"`
			Comment   string `json:"comment"`
			Tier      string `json:"tier"` // "" | "standard" | "privileged" | "dind"
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid commit payload")
			return
		}
		id, err := s.docker.Commit(r.Context(), req.Container, req.Repo, req.Tag, req.Comment, req.Tier)
		if err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "container committed cleanly", map[string]string{"id": id})

	case "export":
		ref := strings.TrimSpace(r.URL.Query().Get("image"))
		if err := s.docker.ImageExists(r.Context(), ref); err != nil {
			common.WriteErr(w, http.StatusNotFound, err.Error())
			return
		}
		format := strings.ToLower(r.URL.Query().Get("format"))
		useZstd := format == "" || format == "zst" || format == "tar.zst"
		ext := ".tar"
		ctype := "application/x-tar"
		if useZstd {
			ext = ".tar.zst"
			ctype = "application/zstd"
		}
		fname := strings.ReplaceAll(strings.ReplaceAll(ref, "/", "_"), ":", "_") + ext
		w.Header().Set("Content-Type", ctype)
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, fname))
		if err := s.docker.StreamExport(r.Context(), ref, useZstd, w); err != nil {
			log.Printf("docker export error: %v", err)
		}

	case "import":
		if err := dockerext.CheckFreeDisk("/var/lib/docker", 2<<30); err != nil {
			common.WriteErr(w, http.StatusInsufficientStorage, err.Error())
			return
		}
		useZstd := r.URL.Query().Get("format") == "zst" || strings.HasSuffix(strings.ToLower(r.URL.Query().Get("filename")), ".zst")
		if err := s.docker.StreamImport(r.Context(), useZstd, r.Body); err != nil {
			common.WriteErr(w, http.StatusBadRequest, err.Error())
			return
		}
		common.WriteOK(w, "docker image imported cleanly", nil)

	case "sync":
		var req struct {
			Image      string   `json:"image"`
			Satellites []string `json:"satellites"`
		}
		if err := common.DecodeJSONBody(r, &req); err != nil {
			common.WriteErr(w, http.StatusBadRequest, "invalid sync payload")
			return
		}
		synced := make([]string, 0, len(req.Satellites))
		for _, sat := range req.Satellites {
			if err := s.docker.SyncToSatellite(r.Context(), req.Image, sat); err != nil {
				common.WriteErr(w, http.StatusBadGateway, err.Error())
				return
			}
			synced = append(synced, sat)
		}
		common.WriteOK(w, "synced docker image to satellites", synced)

	default:
		common.WriteErr(w, http.StatusNotFound, "unknown docker action")
	}
}

// --- GAP-11: User Custom Syntax Highlight Triggers ---

func (s *server) handleSyntaxProfiles(w http.ResponseWriter, r *http.Request) {
	u, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	dir := filepath.Join(common.DataRoot, "syntax-profiles")
	filePath, err := common.SafeJoin(dir, fmt.Sprintf("pod_%d.json", u.Pod))
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if r.Method == http.MethodGet {
		var triggers []any
		if err := common.ReadJSONFile(filePath, &triggers); err != nil {
			triggers = []any{}
		}
		common.WriteOK(w, "syntax profiles", triggers)
		return
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, 16<<10))
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, "payload exceeds 16 KiB limit")
		return
	}
	var triggers []map[string]string
	if err := json.Unmarshal(raw, &triggers); err != nil {
		common.WriteErr(w, http.StatusBadRequest, "expected JSON array of triggers")
		return
	}
	if err := common.AtomicWriteJSON(filePath, triggers, 0o640); err != nil {
		common.WriteErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	common.WriteOK(w, "syntax triggers saved", triggers)
}

// --- Option 4E-4: Compact Link Hover HUD Live Probe ---

func (s *server) handleLinkInfo(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		common.WriteErr(w, http.StatusMethodNotAllowed, "GET required")
		return
	}
	_, _, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	q := r.URL.Query()
	rawIf := strings.TrimSpace(q.Get("iface"))
	localMAC := linkprobe.NormalizeMAC(q.Get("mac"))
	forceRaw := q.Get("raw") == "1"

	satIP, err := linkprobe.ValidateSatIP(q.Get("sat_ip"))
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	dockerKey, err := linkprobe.ValidateDockerKey(q.Get("docker_key"))
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	ifIdx, _ := strconv.Atoi(strings.TrimSpace(q.Get("if_idx")))
	if ifIdx < 0 || ifIdx > 128 {
		ifIdx = 0
	}

	if rawIf != "" {
		cleanIf, ierr := linkprobe.ValidateIface(rawIf)
		if ierr != nil {
			common.WriteErr(w, http.StatusBadRequest, ierr.Error())
			return
		}
		rawIf = cleanIf
	} else if dockerKey == "" {
		common.WriteErr(w, http.StatusBadRequest, "iface or docker_key is required")
		return
	}

	if satIP != "" {
		ifArg := rawIf
		if ifArg == "" {
			ifArg = "-"
		}
		dkArg := dockerKey
		if dkArg == "" {
			dkArg = "-"
		}
		rawFlag := "0"
		if forceRaw {
			rawFlag = "1"
		}
		cmdArgs := []string{
			"-o", "BatchMode=yes", "-o", "ConnectTimeout=2", "root@" + satIP,
			s.extctl, "link", "probe", ifArg, localMAC, dkArg, strconv.Itoa(ifIdx), rawFlag,
		}
		if localMAC == "" {
			cmdArgs[9] = "-"
		}
		out, serr := exec.CommandContext(r.Context(), "ssh", cmdArgs...).CombinedOutput()
		if serr != nil {
			common.WriteOK(w, "satellite probe unavailable", linkprobe.ProbeResult{Interface: rawIf, SatIP: satIP, Source: "sat-unreachable"})
			return
		}
		var res linkprobe.ProbeResult
		if jerr := json.Unmarshal([]byte(strings.TrimSpace(string(out))), &res); jerr != nil {
			common.WriteOK(w, "satellite probe parse fallback", linkprobe.ProbeResult{Interface: rawIf, SatIP: satIP, Source: "sat-unreachable"})
			return
		}
		res.SatIP = satIP
		common.WriteOK(w, "satellite link info", res)
		return
	}

	if dockerKey != "" {
		if res, found := linkprobe.InspectDocker(r.Context(), s.docker, dockerKey, ifIdx); found {
			common.WriteOK(w, "docker link info", res)
			return
		}
		if rawIf == "" {
			common.WriteOK(w, "docker link info", linkprobe.ProbeResult{Interface: fmt.Sprintf("eth%d", ifIdx), Source: "docker"})
			return
		}
	}

	res, perr := s.linkMgr.ProbeLocal(r.Context(), rawIf, localMAC, forceRaw)
	if perr != nil {
		common.WriteErr(w, http.StatusBadRequest, perr.Error())
		return
	}
	common.WriteOK(w, "link info", res)
}
