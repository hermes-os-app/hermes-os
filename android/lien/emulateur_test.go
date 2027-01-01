package lien

import (
	"context"
	"crypto/tls"
	"io"
	"net/http"
	"net/http/httptest"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"tailscale.com/net/netns"
	"tailscale.com/tailcfg"
	"tailscale.com/tsnet"
	"tailscale.com/tstest/integration"
	"tailscale.com/tstest/integration/testcontrol"
	"tailscale.com/types/logger"
)

// Un faux Tailscale et un faux PC pour l'émulateur. Sans HERMES_ESSAI_IP (l'adresse de cette machine, vue de l'émulateur), rien.
//
//	HERMES_ESSAI_IP=192.168.1.x HERMES_ESSAI_PAGES=…/mobile HERMES_ESSAI_CERT=dossier go test -run Emulateur -timeout 1h
//
// Le téléphone s'y connecte avec `gradle assembleDebug -Pcontrole=http://IP:18080 -Padresse=https://monpc.essai.ts.net`.
func TestEmulateur(t *testing.T) {
	ip := os.Getenv("HERMES_ESSAI_IP")
	if ip == "" {
		t.Skip("essai lancé à la main")
	}
	netns.SetEnabled(false)
	controle := &testcontrol.Server{DERPMap: integration.RunDERPAndSTUN(t, logger.Discard, ip), DNSConfig: &tailcfg.DNSConfig{Proxied: true},
		MagicDNSDomain: "essai.ts.net", Logf: logger.Discard, AllNodesSameUser: true, ExplicitBaseURL: "http://" + ip + ":18080"}
	go http.ListenAndServe(ip+":18080", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/auth/") { // la page du compte : l'ouvrir suffit
			t.Log("page du compte ouverte :", controle.CompleteAuth(r.URL.Path))
			io.WriteString(w, "<h1>Compte relie</h1>")
			return
		}
		if r.URL.Path == "/favicon.ico" { // le faux Tailscale s'arrête sur une adresse inconnue
			http.NotFound(w, r)
			return
		}
		controle.ServeHTTP(w, r)
	}))
	time.Sleep(300 * time.Millisecond)
	pc := &tsnet.Server{Dir: t.TempDir(), Hostname: "monpc", ControlURL: "http://" + ip + ":18080", Logf: logger.Discard, UserLogf: logger.Discard, Ephemeral: true}
	t.Cleanup(func() { pc.Close() })
	ctx, stop := context.WithTimeout(context.Background(), 40*time.Second)
	defer stop()
	if _, err := pc.Up(ctx); err != nil {
		t.Fatal(err)
	}
	controle.RequireAuth = true
	l, err := pc.Listen("tcp", ":443")
	if err != nil {
		t.Fatal(err)
	}
	d := os.Getenv("HERMES_ESSAI_CERT")
	cert, err := tls.LoadX509KeyPair(d+"/pc.crt", d+"/pc.key")
	if err != nil {
		t.Fatal(err)
	}
	var h http.Handler = http.StripPrefix("/mobile/", http.FileServer(http.Dir(os.Getenv("HERMES_ESSAI_PAGES"))))
	if v := os.Getenv("HERMES_ESSAI_VERS"); v != "" { // la vraie porte, avec ses flux
		u, _ := url.Parse(v)
		h = httputil.NewSingleHostReverseProxy(u)
	}
	s := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		t.Log(r.Method, r.URL.Path)
		h.ServeHTTP(w, r)
	}))
	s.Listener = l
	s.TLS = &tls.Config{Certificates: []tls.Certificate{cert}}
	s.StartTLS()
	t.Log("prêt")
	select {}
}
