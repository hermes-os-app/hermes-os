package lien

import (
	"bufio"
	"context"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"path/filepath"
	"testing"
	"time"

	"tailscale.com/net/netns"
	"tailscale.com/tailcfg"
	"tailscale.com/tsnet"
	"tailscale.com/tstest/integration"
	"tailscale.com/tstest/integration/testcontrol"
	"tailscale.com/types/logger"
)

func etat(t *testing.T) map[string]string {
	t.Helper()
	d := map[string]string{}
	if err := json.Unmarshal([]byte(Etat()), &d); err != nil {
		t.Fatal(err)
	}
	return d
}

func attendre(t *testing.T, voulu string) map[string]string {
	t.Helper()
	fin := time.Now().Add(40 * time.Second)
	for time.Now().Before(fin) {
		if d := etat(t); d["etat"] == voulu {
			return d
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatalf("jamais « %s » : %s", voulu, Etat())
	return nil
}

func reponse(t *testing.T, port int, demande string) int {
	t.Helper()
	c, err := net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	io.WriteString(c, demande)
	r, err := http.ReadResponse(bufio.NewReader(c), nil)
	if err != nil {
		t.Fatal(err)
	}
	return r.StatusCode
}

// Un faux Tailscale sur la boucle locale : connexion au compte, page du PC, redémarrage sans compte.
func TestDuCompteALaPageDuPC(t *testing.T) {
	netns.SetEnabled(false)
	t.Cleanup(func() { netns.SetEnabled(true) })
	controle := &testcontrol.Server{DERPMap: integration.RunDERPAndSTUN(t, logger.Discard, "127.0.0.1"),
		DNSConfig: &tailcfg.DNSConfig{Proxied: true}, MagicDNSDomain: "essai.ts.net", Logf: logger.Discard, AllNodesSameUser: true}
	controle.HTTPTestServer = httptest.NewServer(controle)
	t.Cleanup(controle.HTTPTestServer.Close)
	base := controle.HTTPTestServer.URL

	pc := &tsnet.Server{Dir: t.TempDir(), Hostname: "monpc", ControlURL: base, Logf: logger.Discard, UserLogf: logger.Discard, Ephemeral: true}
	t.Cleanup(func() { pc.Close() })
	ctx, stop := context.WithTimeout(context.Background(), 40*time.Second)
	defer stop()
	if _, err := pc.Up(ctx); err != nil {
		t.Fatal(err)
	}
	l, err := pc.Listen("tcp", ":443")
	if err != nil {
		t.Fatal(err)
	}
	page := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "la page du PC") }))
	page.Listener = l
	page.StartTLS()
	t.Cleanup(page.Close)

	controle.RequireAuth = true // le téléphone, lui, doit se connecter au compte
	dossier := filepath.Join(t.TempDir(), "lien")
	port, err := Demarrer(dossier, "telephone", "monpc.essai.ts.net", base, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(Arreter)
	if d := attendre(t, "connexion"); !controle.CompleteAuth(d["url"]) {
		t.Fatalf("page de connexion inconnue : %v", d)
	}
	attendre(t, "pret")

	lirePage := func(port int) {
		t.Helper()
		u, _ := url.Parse(fmt.Sprintf("http://127.0.0.1:%d", port))
		c := &http.Client{Timeout: 30 * time.Second, Transport: &http.Transport{Proxy: http.ProxyURL(u), TLSClientConfig: &tls.Config{InsecureSkipVerify: true}}}
		r, err := c.Get("https://monpc.essai.ts.net/mobile/")
		if err != nil {
			t.Fatal(err)
		}
		defer r.Body.Close()
		if b, _ := io.ReadAll(r.Body); string(b) != "la page du PC" {
			t.Fatalf("reçu %q", b)
		}
	}
	lirePage(port)
	if autre, err := Demarrer(dossier, "telephone", "MonPC.essai.ts.net.", base, nil); err != nil || autre != port {
		t.Fatalf("un second nœud s'est ouvert : %d, %v", autre, err)
	}

	for _, d := range []string{"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n", "CONNECT monpc.essai.ts.net:22 HTTP/1.1\r\nHost: monpc.essai.ts.net:22\r\n\r\n",
		"GET http://monpc.essai.ts.net/ HTTP/1.1\r\nHost: monpc.essai.ts.net\r\n\r\n"} {
		if s := reponse(t, port, d); s != 403 {
			t.Errorf("%q : %d, le mandataire ne sert que le PC en https", d, s)
		}
	}

	// L'application fermée puis rouverte : plus de compte à saisir.
	Arreter()
	if etat(t)["etat"] != "arret" {
		t.Fatal("encore ouvert")
	}
	if port, err = Demarrer(dossier, "telephone", "monpc.essai.ts.net", base, nil); err != nil {
		t.Fatal(err)
	}
	attendre(t, "pret")
	ReseauChange()
	lirePage(port)
}

func TestLesInterfacesDuTelephone(t *testing.T) {
	l := lire("wlan0|31|1500|um|192.168.1.12/24,fe80::1/64\nlo|1|65536|ul|127.0.0.1/8\nillisible\n")
	if len(l) != 2 || l[0].Name != "wlan0" || len(l[0].AltAddrs) != 2 || l[0].Flags&net.FlagUp == 0 || !l[1].IsLoopback() {
		t.Fatalf("%+v", l)
	}
}
