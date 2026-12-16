# Accendi PC — accensione remota con Wake-on-LAN

App per iPhone (iOS 17 o successivo) che accende il PC da qualunque posto: dalla Wi-Fi di casa, dalla rete mobile o da un'altra rete. Il sistema continua a funzionare anche quando il modem si riavvia e cambia IP. Per installarla **non serve un Mac** (vedi la [sezione 4](#4-installa-lapp-senza-mac)).

---

## 1. Due modi per farlo funzionare

Un PC spento non può ricevere nulla da Internet: deve esserci qualcosa di acceso in casa che riceve il comando e lo passa al PC. Hai due possibilità.

| | **Percorso A — solo router** | **Percorso B — con relay** |
|---|---|---|
| Dispositivi in più | Nessuno: usa il router che hai già | Un dispositivo sempre acceso (es. Raspberry Pi) |
| Funziona se l'operatore usa il CGNAT | No | Sì |
| Richiede di configurare il router | Sì: DNS dinamico e inoltro di una porta UDP | No (con Tailscale) |
| Mostra se il PC è acceso | No | Sì |
| Modalità nell'app | **Diretta** | **Relay** |

**Parti dal Percorso A.** Passa al B solo se il tuo operatore usa il CGNAT o se il router non permette le configurazioni necessarie.

---

## 2. Prepara il PC (vale per entrambi i percorsi)

### BIOS/UEFI
I nomi cambiano in base al produttore della scheda madre.
- **Attiva:** "Wake on LAN", "Power On By PCI-E", "Resume by PCI-E Device" oppure "Wake on PME".
- **Disattiva:** "ErP Ready", "EuP 2013" oppure "Deep Sleep". Queste opzioni tolgono corrente alla scheda di rete a PC spento.

### Windows 10/11
1. Apri **Gestione dispositivi → Schede di rete →** la scheda Ethernet **→ Proprietà**.
2. Nella scheda **Risparmio energia** spunta "Consenti al dispositivo di riattivare il computer" e "Consenti solo a un magic packet di riattivare il computer".
3. Nella scheda **Avanzate**:
   - imposta "Wake on Magic Packet" su Attivato;
   - se ci sono, imposta su Attivato anche "Shutdown Wake-On-Lan" (o "Wake from shutdown"), "ARP Offload" e "NS Offload";
   - imposta "Energy Efficient Ethernet" e "Green Ethernet" su Disattivato.
4. **Disattiva l'avvio rapido**: Pannello di controllo → Opzioni risparmio energia → Specifica comportamento pulsanti di alimentazione → Modifica impostazioni attualmente non disponibili → togli la spunta da "Attiva avvio rapido".
5. **Annota il MAC**: apri il Prompt dei comandi, scrivi `ipconfig /all` e copia l'"Indirizzo fisico" della scheda Ethernet (es. `3C-7C-3F-12-34-56`).

Il PC deve essere **collegato al router con il cavo**: dal Wi-Fi quasi mai si riaccende da spento.

> Dopo un blackout alcune schede madri non riattivano il Wake-on-LAN finché il PC non viene acceso e spento normalmente una volta.

---

## 3. Percorso A — solo telefono e router

```
iPhone ──Internet──► nome DDNS (casa.esempio.net) ──► router ──broadcast──► PC
```

L'app invia il magic packet in UDP al nome DDNS di casa. Il router lo riceve e lo inoltra al PC. iOS permette alle app di inviare pacchetti UDP verso un singolo indirizzo senza permessi speciali; serve invece un'autorizzazione di Apple per il broadcast, che qui fa il router.

### A1. Controlla di non essere dietro CGNAT
1. Entra nella pagina del router (di solito `http://192.168.1.1`) e cerca l'**IP WAN** o "IP pubblico" nella pagina di stato.
2. Confrontalo con quello che vedi su un sito come "qual è il mio IP".
   - **Sono uguali:** puoi andare avanti.
   - **Sono diversi**, oppure l'IP WAN inizia con 100.64–100.127, 10., 172.16–172.31 o 192.168.: sei dietro **CGNAT** e il Percorso A non può funzionare. Chiedi all'operatore un IP pubblico (molti lo concedono su richiesta, a volte a pagamento) oppure passa al [Percorso B](#6-percorso-b--con-relay).

### A2. Attiva il DNS dinamico (DDNS) sul router
È ciò che risolve il cambio di IP: dopo ogni riavvio del modem il router comunica il nuovo IP al servizio DDNS, e il nome (es. `casa-mario.ddns.net`) punta sempre a casa tua.
1. Nella pagina del router cerca **"DNS dinamico"**, "DDNS" o "Dynamic DNS" e guarda quali servizi supporta (No-IP, Dynu, DynDNS, DuckDNS…).
2. Crea un account gratuito su uno di quei servizi e scegli un nome. Alcuni servizi gratuiti chiedono di confermare il nome ogni 30 giorni.
3. Inserisci nome, utente e password nel router e salva. Lo stato dovrebbe diventare "aggiornato" o "connesso".

Se il router non ha il DDNS, il Percorso A funziona solo se l'operatore ti dà un **IP statico**.

### A3. Inoltra una porta UDP al PC
Nella sezione **"Port forwarding"**, "Inoltro porte", "Virtual server" o "NAT" crea questa regola:

| Campo | Valore |
|---|---|
| Protocollo | UDP |
| Porta esterna | 9 (oppure una a scelta, es. 40009) |
| IP interno | l'**indirizzo di broadcast** della rete: se il router è `192.168.1.1`, è `192.168.1.255` |
| Porta interna | 9 |

**Se il router non accetta l'indirizzo che finisce con .255**, hai tre alternative:
- **Inoltra la porta all'IP del PC.**
  - Prima crea una prenotazione DHCP (detta anche "IP statico") per il PC.
  - Poi, per spegnerlo, usa **Sospendi** invece di Arresta: in sospensione la scheda di rete continua a rispondere al router (ARP Offload, attivato nella sezione 2), quindi l'inoltro funziona anche dopo un riavvio del modem.
  - Con lo spegnimento completo l'inoltro all'IP del PC funziona solo per pochi minuti, e mai dopo un riavvio del modem.
- **Router avanzati (OpenWrt, DD-WRT…):** puoi creare una voce ARP statica che associa un IP libero (es. `192.168.1.254`) al MAC `FF:FF:FF:FF:FF:FF` e inoltrare la porta a quell'IP.
- **Wake-on-LAN integrato:** alcuni router hanno una funzione di accensione del PC nella loro app, utilizzabile anche da fuori casa.

### A4. Configura l'app
Tocca **+** e compila:
- **Nome**: come vuoi;
- **MAC**: quello annotato nella sezione 2;
- **Modalità**: **Diretta**;
- **Indirizzo**: il nome DDNS (es. `casa-mario.ddns.net`);
- **Porta UDP**: la porta esterna scelta in A3.

### A5. Prova
1. Spegni il PC.
2. **Disattiva il Wi-Fi dell'iPhone** e usa la rete mobile.
3. Tocca **Accendi**: l'app mostra "Comando inviato" e il PC dovrebbe avviarsi in pochi secondi.
4. Ripeti la prova dopo aver riavviato il modem. Aspetta qualche minuto, perché il router aggiorni il DDNS.

Dalla Wi-Fi di casa funziona solo se il router supporta il "NAT loopback" (detto anche "hairpin NAT"). Se non funziona, a casa usa la rete mobile.

### Cosa succede quando il modem si riavvia

| Cosa cambia | Effetto | Soluzione nel Percorso A |
|---|---|---|
| IP pubblico di casa | Il vecchio indirizzo non vale più | Il router aggiorna il DDNS e l'app risolve il nome a ogni invio |
| IP locale del PC | Un inoltro all'IP del PC finisce nel posto sbagliato | Con il broadcast (.255) non conta. Inoltrando all'IP del PC serve una prenotazione DHCP |
| Memoria ARP del router | Il router "dimentica" il PC spento | Con il broadcast non conta. Inoltrando all'IP del PC serve la sospensione con ARP Offload |

**Limiti del Percorso A:**
- l'app non può sapere se il PC si è acceso davvero;
- per qualche minuto dopo un riavvio del modem il nome DDNS può puntare ancora al vecchio IP.

---

## 4. Installa l'app senza Mac

Ti servono:
- il PC Windows;
- il cavo dell'iPhone;
- un account GitHub gratuito;
- un Apple ID.

Funziona così:
1. un Mac nel cloud di GitHub compila l'app;
2. **Sideloadly**, sul PC, la firma con il tuo Apple ID e la installa sull'iPhone.

### Passo 1 — Compila l'app su GitHub
1. Crea un account su **github.com**.
2. Crea un nuovo repository: menu **+ → New repository**, nome `accendi-pc`.
   - **Public**: le compilazioni sono gratuite e illimitate. Il codice non contiene dati personali, perché indirizzi e token restano solo sul telefono.
   - **Private**: hai un credito mensile gratuito che basta per alcune compilazioni (i minuti su Mac costano di più).
3. Estrai `AccendiPC.zip` sul PC. Nella pagina del repository scegli **"uploading an existing file"** e trascina **il contenuto** della cartella `AccendiPC`, cioè `.github`, `ios`, `relay` e `README.md`. Poi premi **Commit changes**.
   - Se la cartella `.github` non viene caricata: **Add file → Create new file**, scrivi come nome `.github/workflows/build-ios.yml`, incolla il contenuto del file omonimo e premi Commit.
4. Apri la scheda **Actions**. Se richiesto, abilita i workflow, poi scegli **Compila app iOS → Run workflow**. Ci vogliono circa 5–10 minuti.
5. Quando compare la **spunta verde**, apri l'esecuzione e scarica **AccendiPC-ipa** dalla sezione **Artifacts**. Estrai il file `AccendiPC.ipa`.
   - Se compare una **X rossa**, apri il passaggio "Elenca gli errori di compilazione" e incolla quelle righe in chat: le correggo.

### Passo 2 — Installa con Sideloadly (Windows)
1. Installa **iTunes scaricato dal sito Apple** (non quello del Microsoft Store, che con Sideloadly non funziona). Se Sideloadly lo chiede, installa anche iCloud dal sito Apple.
2. Installa **Sideloadly** da `sideloadly.io`.
3. Collega l'iPhone con il cavo, sbloccalo e conferma **"Autorizza questo computer"**.
4. In Sideloadly:
   - trascina `AccendiPC.ipa`;
   - inserisci il tuo Apple ID e premi **Start**;
   - inserisci password e codice di verifica quando richiesti;
   - nelle opzioni avanzate attiva l'**aggiornamento automatico**.

   Se preferisci non usare il tuo Apple ID principale in un programma di terze parti, puoi crearne uno secondario.
5. Sull'iPhone:
   - attiva **Impostazioni → Privacy e sicurezza → Modalità sviluppatore** (serve un riavvio);
   - poi vai in **Impostazioni → Generali → VPN e gestione dispositivi**, tocca il tuo Apple ID e scegli **Autorizza**.

### Ogni 7 giorni
Con un Apple ID gratuito l'app installata così smette di aprirsi dopo 7 giorni, e puoi tenere al massimo 3 app installate in questo modo.
- **Con l'aggiornamento automatico attivo**, Sideloadly rinnova l'app da solo se il PC è acceso e sulla stessa Wi-Fi dell'iPhone.
- **In alternativa** ricollega l'iPhone e reinstalla lo stesso `.ipa` con lo stesso Apple ID: di norma i PC salvati nell'app restano.

**Alternative:**
- **Apple Developer Program** (abbonamento annuale): con un account a pagamento la firma dura un anno.
- **Senza compilare nulla**: qualunque app Wake-on-LAN dell'App Store che permetta di inserire un nome host e una porta funziona con la stessa configurazione del Percorso A.

---

## 5. Siri, tasto Azione e automazioni
- Puoi dire "*Accendi PC Studio con Accendi PC*" oppure "*Usa Accendi PC*" (in questo caso Siri chiede quale PC).
- In **Comandi Rapidi** trovi l'azione **Accendi PC**. Puoi assegnarla al tasto Azione, a un widget o a un'automazione, ad esempio "quando arrivo a casa".

---

## 6. Percorso B — con relay

Usalo se sei dietro CGNAT o se il router non permette l'inoltro della sezione 3.

```
iPhone ──Tailscale (HTTPS)──► relay in casa (Raspberry Pi, NAS…) ──broadcast──► PC
```

Il relay (`relay/wol_relay.py`, Python, nessuna dipendenza) riceve il comando e invia il magic packet sulla rete di casa. Dice anche se il PC è acceso, e se il PC cambia IP lo ritrova dal MAC. Con **Tailscale** non devi aprire porte sul router, funziona anche dietro CGNAT e l'indirizzo resta fisso quando il modem cambia IP.

### Installazione (esempio con Raspberry Pi)
```bash
mkdir -p ~/wol-relay && cd ~/wol-relay      # copia qui i file della cartella relay/
python3 wol_relay.py --init                 # crea config.json e mostra il token
nano config.json                            # nome, MAC e IP del PC
python3 wol_relay.py --wake pc              # prova a PC spento
sudo cp wol-relay.service /etc/systemd/system/   # controlla utente e percorso nel file
sudo systemctl daemon-reload && sudo systemctl enable --now wol-relay
```
- **Con Docker (NAS):** `docker compose up -d --build`. `network_mode: host` è obbligatorio.
- **Per vedere le reti rilevate:** `python3 wol_relay.py --networks`.

### Raggiungerlo da fuori con Tailscale
1. Sul relay:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   ```
2. Installa l'app Tailscale sull'iPhone e accedi con lo stesso account.
3. Sul relay esegui `sudo tailscale serve --bg 8765`. Il comando stampa un indirizzo come `https://raspberrypi.nome-tailnet.ts.net`.
4. Nell'app tocca l'ingranaggio e inserisci indirizzo e token, poi tocca **Prova connessione** e **Importa PC dal relay**.

Se non vuoi installare Tailscale sull'iPhone, usa `sudo tailscale funnel --bg 8765`. Il relay diventa raggiungibile da Internet, protetto dal token e dal blocco dopo 10 tentativi sbagliati.

### Extra del relay
- **Web app:** apri l'indirizzo del relay in Safari, poi **Condividi → Aggiungi alla schermata Home**.
- **API per Comandi Rapidi** (tutte richiedono l'intestazione `Authorization: Bearer <token>`):
  - `POST /api/wake` con `{"id":"studio"}`;
  - `GET /api/status?id=studio`;
  - `GET /api/devices`.

---

## 7. Problemi comuni

**Il PC non si accende**
- A PC spento, le luci della porta di rete sul PC devono restare accese. Se sono spente, ricontrolla ErP/Deep Sleep nel BIOS.
- Ricontrolla l'avvio rapido di Windows e le opzioni della scheda di rete (sezione 2).
- **Percorso A:**
  - prova dalla rete mobile, non dalla Wi-Fi di casa;
  - controlla che il nome DDNS punti all'IP attuale: deve coincidere con quello del sito "qual è il mio IP";
  - controlla che la regola sia UDP e che la porta nell'app sia quella esterna.

**Errore "Impossibile trovare «…». Controlla il nome DDNS"**
- Il nome DDNS è scritto male oppure il servizio non è ancora aggiornato.

**Errore "iOS non permette alle app di inviare pacchetti broadcast"**
- Nell'app hai scritto un indirizzo che finisce con .255. Lì va il nome DDNS: il .255 va solo nella regola del router.

**Sideloadly non vede l'iPhone**
- Reinstalla iTunes dal sito Apple (non dal Microsoft Store), poi ricollega e sblocca l'iPhone.

---

## 8. Sicurezza
- Il magic packet può solo **accendere** il PC: non permette di accedere ai file né di controllarlo.
- **Percorso A:** la porta UDP inoltrata riceve solo pacchetti di accensione. Nel caso peggiore, qualcuno che conosce nome DDNS, porta e MAC potrebbe accendere il PC.
- **Percorso B:** il relay è protetto da un token. Con Tailscale `serve` non è esposto su Internet.

---

## Struttura del progetto

```
AccendiPC/
├── README.md                       questa guida
├── .github/workflows/build-ios.yml compilazione nel cloud (senza Mac)
├── ios/
│   ├── AccendiPC.xcodeproj         progetto Xcode (iOS 17+)
│   ├── AccendiPC-Info.plist        permessi di rete
│   └── AccendiPC/                  codice SwiftUI: app, rete, Siri
└── relay/                          solo per il Percorso B
    ├── wol_relay.py                relay + web app (Python 3.9+)
    ├── config.example.json
    ├── wol-relay.service           avvio automatico (systemd)
    ├── Dockerfile
    └── docker-compose.yml
```
