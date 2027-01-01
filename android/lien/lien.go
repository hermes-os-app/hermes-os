// Package lien relie l'application au PC par Tailscale, sans l'application Tailscale ni VPN : un nœud en espace utilisateur, et un
// mandataire local par lequel passent les seules pages du PC. Le chiffrement TLS va toujours de la page au PC.
package lien

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"

	"tailscale.com/envknob"
	"tailscale.com/ipn"
	"tailscale.com/net/netmon"
	"tailscale.com/tsnet"
)

// Reseau dit les interfaces du téléphone, une par ligne : nom|indice|mtu|drapeaux|adresse/préfixe,…
// Android refuse `net.Interfaces` aux applications ; Java les donne.
type Reseau interface {
	Interfaces() string
}

const (
	attenteAppel = 25 * time.Second
	attenteTete  = 10 * time.Second
)

var (
	verrou  sync.Mutex
	courant *noeud
)

type noeud struct {
	srv    *tsnet.Server
	ecoute net.Listener
	hote   string
	fin    context.CancelFunc

	mu     sync.Mutex
	etat   string
	url    string
	erreur string
}

// Demarrer ouvre le nœud et rend le port du mandataire local. `hote` est le nom du PC, seul joignable. `controle` est vide, sauf
// dans les essais. Rappelé avec le même PC, il rend le port déjà ouvert.
func Demarrer(dossier, nom, hote, controle string, r Reseau) (port int, err error) {
	defer func() {
		if p := recover(); p != nil {
			err = fmt.Errorf("%v", p)
		}
	}()
	verrou.Lock()
	defer verrou.Unlock()
	hote = strings.ToLower(strings.TrimSuffix(hote, "."))
	if hote == "" {
		return 0, errors.New("adresse du PC absente")
	}
	if courant != nil {
		if courant.hote == hote {
			return courant.port(), nil
		}
		courant.fermer()
		courant = nil
	}
	if r != nil {
		netmon.RegisterInterfaceGetter(func() ([]netmon.Interface, error) { return lire(r.Interfaces()), nil })
	}
	// Tailscale enverrait ses journaux techniques chez lui.
	envknob.SetNoLogsNoSupport()
	if err := os.MkdirAll(dossier, 0o700); err != nil {
		return 0, err
	}
	// Android ne donne ni dossier personnel ni dossier de travail : sans eux, Tailscale arrête le programme entier.
	for _, v := range []string{"TS_LOGS_DIR", "HOME", "TMPDIR"} {
		if runtime.GOOS == "android" {
			os.Setenv(v, dossier)
		}
	}
	rien := func(string, ...any) {}
	n := &noeud{hote: hote, etat: "demarre", srv: &tsnet.Server{Dir: dossier, Hostname: nom, ControlURL: controle, Logf: rien, UserLogf: rien}}
	if err := n.srv.Start(); err != nil {
		return 0, err
	}
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		n.srv.Close()
		return 0, err
	}
	n.ecoute = l
	ctx, fin := context.WithCancel(context.Background())
	n.fin = fin
	go n.suivre(ctx)
	go n.servir()
	courant = n
	return n.port(), nil
}

// Etat rend {"etat","url","erreur"}. etat : arret, demarre, connexion (url à ouvrir), approbation, pret, erreur.
func Etat() string {
	verrou.Lock()
	n := courant
	verrou.Unlock()
	d := map[string]string{"etat": "arret"}
	if n != nil {
		n.mu.Lock()
		d = map[string]string{"etat": n.etat, "url": n.url, "erreur": n.erreur}
		n.mu.Unlock()
	}
	b, _ := json.Marshal(d)
	return string(b)
}

// ReseauChange prévient d'un passage du Wi-Fi à la 4G : sans lui, la reprise attend un délai de garde.
func ReseauChange() {
	verrou.Lock()
	defer verrou.Unlock()
	if courant != nil {
		if m, ok := courant.srv.Sys().NetMon.GetOK(); ok {
			m.InjectEvent()
		}
	}
}

// Arreter ferme le nœud. L'accès reste enregistré.
func Arreter() {
	verrou.Lock()
	defer verrou.Unlock()
	if courant != nil {
		courant.fermer()
		courant = nil
	}
}

func (n *noeud) port() int { return n.ecoute.Addr().(*net.TCPAddr).Port }

func (n *noeud) fermer() {
	n.fin()
	n.ecoute.Close()
	n.srv.Close()
}

func (n *noeud) poser(etat, url, erreur string) {
	n.mu.Lock()
	n.etat, n.url, n.erreur = etat, url, erreur
	n.mu.Unlock()
}

// suivre recopie l'état du nœud, et demande une page de connexion quand il n'a pas d'accès.
func (n *noeud) suivre(ctx context.Context) {
	for ctx.Err() == nil {
		n.ecouterBus(ctx)
		select {
		case <-ctx.Done():
		case <-time.After(2 * time.Second):
		}
	}
}

func (n *noeud) ecouterBus(ctx context.Context) {
	lc, err := n.srv.LocalClient()
	if err != nil {
		n.poser("erreur", "", err.Error())
		return
	}
	bus, err := lc.WatchIPNBus(ctx, ipn.NotifyInitialState)
	if err != nil {
		return
	}
	defer bus.Close()
	demande := false
	for {
		m, err := bus.Next()
		if err != nil {
			return
		}
		if m.ErrMessage != nil {
			n.poser("erreur", "", *m.ErrMessage)
		}
		if m.BrowseToURL != nil && *m.BrowseToURL != "" {
			n.poser("connexion", *m.BrowseToURL, "")
		}
		if m.State == nil {
			continue
		}
		switch *m.State {
		case ipn.Running:
			demande = false
			n.poser("pret", "", "")
		case ipn.NeedsMachineAuth:
			n.poser("approbation", "", "")
		case ipn.NeedsLogin:
			if !demande {
				demande = true
				n.poser("demarre", "", "")
				_ = lc.StartLoginInteractive(ctx)
			}
		case ipn.Starting, ipn.NoState, ipn.Stopped:
			n.poser("demarre", "", "")
		}
	}
}

func (n *noeud) servir() {
	for {
		c, err := n.ecoute.Accept()
		if err != nil {
			return
		}
		go n.passer(c)
	}
}

// permis : le PC, en https seulement. Toute application du téléphone peut joindre ce port local ; elle n'y trouve que la porte du PC,
// qui exige un jeton d'appareil.
func (n *noeud) permis(cible string) bool {
	h, p, err := net.SplitHostPort(cible)
	return err == nil && strings.EqualFold(strings.TrimSuffix(h, "."), n.hote) && (p == "443" || p == "8443")
}

func (n *noeud) passer(c net.Conn) {
	defer c.Close()
	_ = c.SetReadDeadline(time.Now().Add(attenteTete))
	r := bufio.NewReader(c)
	req, err := http.ReadRequest(r)
	if err != nil {
		return
	}
	if req.Method != http.MethodConnect || !n.permis(req.Host) {
		io.WriteString(c, "HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
		return
	}
	_ = c.SetReadDeadline(time.Time{})
	ctx, fin := context.WithTimeout(context.Background(), attenteAppel)
	pc, err := n.srv.Dial(ctx, "tcp", req.Host)
	fin()
	if err != nil {
		io.WriteString(c, "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
		return
	}
	defer pc.Close()
	if _, err := io.WriteString(c, "HTTP/1.1 200 Connection established\r\n\r\n"); err != nil {
		return
	}
	fini := make(chan struct{}, 2)
	copier := func(vers net.Conn, de io.Reader) {
		_, _ = io.Copy(vers, de)
		if d, ok := vers.(interface{ CloseWrite() error }); ok {
			_ = d.CloseWrite()
		}
		fini <- struct{}{}
	}
	go copier(pc, r)
	go copier(c, pc)
	<-fini
	<-fini
}

func lire(texte string) []netmon.Interface {
	var sortie []netmon.Interface
	for _, l := range strings.Split(texte, "\n") {
		p := strings.Split(strings.TrimSpace(l), "|")
		if len(p) != 5 {
			continue
		}
		indice, _ := strconv.Atoi(p[1])
		mtu, _ := strconv.Atoi(p[2])
		var f net.Flags
		for lettre, d := range map[string]net.Flags{"u": net.FlagUp | net.FlagRunning, "l": net.FlagLoopback, "p": net.FlagPointToPoint, "m": net.FlagMulticast} {
			if strings.Contains(p[3], lettre) {
				f |= d
			}
		}
		i := netmon.Interface{Interface: &net.Interface{Name: p[0], Index: indice, MTU: mtu, Flags: f}, AltAddrs: []net.Addr{}}
		for _, a := range strings.Split(p[4], ",") {
			if x, err := netip.ParsePrefix(a); err == nil {
				i.AltAddrs = append(i.AltAddrs, &net.IPNet{IP: x.Addr().AsSlice(), Mask: net.CIDRMask(x.Bits(), x.Addr().BitLen())})
			}
		}
		sortie = append(sortie, i)
	}
	return sortie
}
