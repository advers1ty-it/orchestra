"""Backup e ripristino visti dall'interfaccia.

Le rotte espongono quello che fa `orchestra backup`/`restore`, con una
differenza: qui si sceglie il profilo da un elenco che porta il percorso
scritto accanto. Un hash non si sceglie; `D:\\orchestra` sì.

Il ripristino si rifiuta a turno in corso. Sostituire i database mentre
l'agente sta scrivendo non e' una corsa che si vince: e' un file aperto
da due connessioni, e il risultato non e' ne' i dati vecchi ne' quelli
nuovi.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import urllib.parse
from typing import Any

from .rotte import rotta


class RotteBackup:
    @rotta("GET", "/api/backup")
    def _r_get_backup(self, path: str, body: dict[str, Any], s: Any) -> None:
        # Una lettura sola per disegnare tutto il pannello: installazioni,
        # archivi gia' presenti, e la cartella dove finiscono i nuovi.
        # Due richieste per una schermata che si apre di rado sono due
        # occasioni di restare a meta'.
        from . import backup as bkp
        from . import dati as dati_mod

        try:
            self._json({
                "ok": True,
                "installazioni": dati_mod.installazioni(),
                "archivi": bkp.archivi(),
                "cartella": bkp.posizione_predefinita(),
                "corrente": bkp.cartella_dati(),
                "ultimo_ripristino": bkp.ultimo_ripristino(),
                "max_caricamento_mb": bkp.MAX_ARCHIVIO // (1024 * 1024),
            })
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    @rotta("GET", "/api/backup/scarica")
    def _r_get_backup_scarica(self, path: str, body: dict[str, Any],
                              s: Any) -> None:
        # Solo gli archivi dell'elenco: un percorso scelto a mano potrebbe
        # leggere qualunque file del server. Lo zip esce a pezzi, senza
        # caricarlo tutto in memoria.
        from . import backup as bkp

        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        archivio = (q.get("archivio") or [""])[0].strip()
        if not archivio:
            self._json({"error": "manca l'archivio da scaricare"}, 400)
            return
        if not bkp.archivio_ammesso(archivio):
            self._json({"error": "archivio non presente nell'elenco dei "
                                 "backup"}, 400)
            return
        percorso = os.path.abspath(os.path.expanduser(archivio))
        try:
            f = open(percorso, "rb")
        except OSError:
            self._json({"error": "archivio non trovato"}, 404)
            return
        nome = os.path.basename(percorso) or "backup.zip"
        ascii_nome = "".join(
            c if 32 <= ord(c) < 127 and c not in '"\\' else "_"
            for c in nome) or "backup.zip"
        citato = urllib.parse.quote(nome, safe="")
        try:
            dimensione = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_nome}\"; "
                f"filename*=UTF-8''{citato}")
            self.send_header("Content-Length", str(dimensione))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with f:
                shutil.copyfileobj(f, self.wfile, 65536)
        except OSError:
            # Il browser si e' chiuso a meta' scaricamento: non e' un 500.
            try:
                f.close()
            except OSError:
                pass

    @rotta("POST", "/api/backup/carica")
    def _r_post_backup_carica(self, path: str, body: dict[str, Any],
                              s: Any) -> None:
        # Il corpo e' lo zip cosi' com'e', non JSON: arriva a pezzi e
        # finisce in un temporaneo nella cartella backup dell'installazione
        # scelta, poi viene validato prima di entrare nell'elenco.
        from . import backup as bkp

        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        profilo = (q.get("profilo") or [""])[0].strip()
        nome = (q.get("nome") or [""])[0]
        try:
            cartella = bkp.posizione_predefinita(profilo or None)
        except bkp.InstallazioneSconosciuta as e:
            self._json({"error": str(e)}, 400)
            return
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            self._json({"error": "manca il file da caricare"}, 400)
            return
        if n > bkp.MAX_ARCHIVIO:
            self._json({
                "error": f"archivio troppo grande ({round(n / 1048576, 1)} "
                         f"MB): il limite e' "
                         f"{bkp.MAX_ARCHIVIO // (1024 * 1024)} MB",
            }, 413)
            self.close_connection = True
            return
        temporaneo = ""
        try:
            os.makedirs(cartella, exist_ok=True)
            fd, temporaneo = tempfile.mkstemp(
                prefix=".carica-", suffix=".zip", dir=cartella)
            letti = 0
            with os.fdopen(fd, "wb") as f:
                while letti < n:
                    pezzo = self.rfile.read(min(65536, n - letti))
                    if not pezzo:
                        break
                    f.write(pezzo)
                    letti += len(pezzo)
            if letti != n:
                raise RuntimeError(
                    "caricamento interrotto: il file non e' arrivato tutto")
            info = bkp.salva_archivio_caricato(
                temporaneo, nome, installazione=profilo or None)
            temporaneo = ""
            self._json({"ok": True, "archivio": info})
        except (RuntimeError, OSError) as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 - il pannello deve poterlo dire
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        finally:
            if temporaneo:
                try:
                    os.remove(temporaneo)
                except OSError:
                    pass

    @rotta("POST", "/api/backup/crea")
    def _r_post_backup_crea(self, path: str, body: dict[str, Any],
                            s: Any) -> None:
        # `profilo` accetta il percorso dell'installazione, il percorso
        # della sua cartella dati, o l'id: sono le tre cose visibili
        # nell'elenco. Vuoto = l'installazione che sta girando.
        from . import backup as bkp

        con_chiavi = bool(body.get("con_chiavi", True))
        profilo = str(body.get("profilo") or "").strip()
        try:
            if body.get("tutte"):
                self._json({"ok": True,
                            "esiti": bkp.crea_tutte(con_chiavi=con_chiavi)})
                return
            esito = bkp.crea("", con_chiavi=con_chiavi,
                             installazione=profilo or None)
            self._json({"ok": True, "esiti": [{**esito, "esito": "ok"}]})
        except bkp.InstallazioneSconosciuta as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 - il pannello deve poterlo dire
            self._json({"error": str(e)}, 500)

    @rotta("POST", "/api/backup/ripristina")
    def _r_post_backup_ripristina(self, path: str, body: dict[str, Any],
                                  s: Any) -> None:
        from . import backup as bkp

        archivio = str(body.get("archivio") or "").strip()
        profilo = str(body.get("profilo") or "").strip()
        if not archivio:
            self._json({"error": "manca l'archivio da ripristinare"}, 400)
            return
        if not bkp.archivio_ammesso(archivio):
            self._json({"error": "archivio non presente nell'elenco dei "
                                 "backup: scegline uno dalla cartella backup"},
                       400)
            return
        sessione = getattr(self.app, "session", None)
        if sessione is not None and getattr(sessione, "busy", False):
            self._json({"error": "c'e' un turno in corso: fermalo prima di "
                                 "ripristinare i dati"}, 409)
            return
        # Le altre installazioni non hanno nessuno che tenga aperti i
        # loro database e si ripristinano subito. L'installazione in uso
        # no: il ripristino si segna e si applica al riavvio, prima che
        # il processo nuovo apra sqlite.
        try:
            bersaglio = bkp._dati(profilo or None)
        except bkp.InstallazioneSconosciuta as e:
            self._json({"error": str(e)}, 400)
            return
        stessa = (os.path.normcase(os.path.abspath(bersaglio)) ==
                  os.path.normcase(os.path.abspath(bkp.cartella_dati())))
        if stessa:
            # L'installazione in uso ha i database aperti: il ripristino
            # viene segnato e applicato al prossimo avvio, prima che il
            # server nuovo apra qualsiasi connessione. Il processo attuale
            # si riavvia da solo dopo la risposta.
            app = self.app
            # Il lock si prende PRIMA di scrivere la richiesta: due clic
            # ravvicinati non devono sovrascrivere o annullare il
            # ripristino gia' programmato dal primo.
            prendi = getattr(app, "_prende_manutenzione", None)
            if callable(prendi) and not prendi():
                self._json({"error": "un aggiornamento o un riavvio e' gia' "
                                     "in corso: riprova fra poco"}, 409)
                return
            preso = callable(prendi)

            def lascia_lock() -> None:
                if not preso:
                    return
                lascia = getattr(app, "_lascia_manutenzione", None)
                if callable(lascia):
                    lascia()

            try:
                bkp.programma_ripristino(
                    archivio, con_chiavi=bool(body.get("con_chiavi", False)))
            except RuntimeError as e:
                lascia_lock()
                self._json({"error": str(e)}, 400)
                return
            except Exception as e:  # noqa: BLE001 - errore imprevisto
                lascia_lock()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)
                return
            programmare = getattr(app, "_programma_riavvio", None)
            if not callable(programmare):
                bkp.annulla_ripristino_pendente()
                lascia_lock()
                self._json({
                    "error": "il server non puo' riavviarsi da solo: ferma "
                             "Orchestra e usa `orchestra restore` da terminale",
                }, 500)
                return
            try:
                programmare()
            except Exception as e:  # noqa: BLE001 - il riavvio non e' partito
                bkp.annulla_ripristino_pendente()
                lascia_lock()
                self._json({"error": f"riavvio non programmato: {e}"}, 500)
                return
            self._json({
                "ok": True,
                "riavvio": True,
                "ripristinati": 0,
                "archivio": os.path.basename(archivio),
                "profilo": bkp._voce(bersaglio).get("percorso") or bersaglio,
                "dati": bersaglio,
            })
            return
        try:
            esito = bkp.ripristina(
                archivio,
                con_chiavi=bool(body.get("con_chiavi", False)),
                installazione=profilo or None,
            )
            self._json({"ok": True, **esito})
        except bkp.InstallazioneSconosciuta as e:
            self._json({"error": str(e)}, 400)
        except RuntimeError as e:
            # Archivio estraneo, rotto, di un formato futuro: sono tutti
            # "non si puo' fare", non "il server e' guasto".
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)
