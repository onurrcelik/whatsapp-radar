"""Komut satırı: python3 -m radar <komut>"""

import argparse
import sys
import threading
import webbrowser

from . import chats, google, page, picker, report, server, store
from .paths import chat_list_path
from .snapshot import SourceError


def cmd_chats(_args) -> None:
    found = chats.list_chats()
    chats.write_chat_list(found)
    one = sum(1 for c in found if c.kind == "birebir")
    print(f"{len(found)} sohbet listelendi ({one} birebir, {len(found) - one} grup).")
    print(f"Liste: {chat_list_path()}")
    print(f"Hariç işaretli: {len(chats.marked_jids())}")


def cmd_pick(_args) -> None:
    picker.serve()
    print(f"Onaylandı. {len(chats.marked_jids())} sohbet hariç tutulacak.")


def cmd_report(args) -> None:
    stats = store.ingest()
    print(f"{stats['chats']} sohbet tarandı, {stats['excluded']} tanesinin içeriği okunmadı; "
          f"{stats['total']} mesaj saklanıyor.")
    _none, data = report.build(use_llm=not args.no_llm)
    if data.get("llm_error"):
        print(f"Uyarı: model analizi eksik: {data['llm_error']}", file=sys.stderr)
    readable = [w for w in data["waiting"] if not w["excluded"]]
    waiting = sum(1 for w in readable if not page.is_closed(w))
    print(f"Modele sorulan sohbet: {data.get('llm_asked', 0)}")
    print(f"Cevap bekleyen: {waiting} · Kapanmış görünen: {len(readable) - waiting} · "
          f"Sessizleşen: {len(data['quiet'])}")
    if not args.no_open:
        serve(not args.no_llm)


def serve(use_llm: bool = True, show: bool = True) -> None:
    """Open the report as a live page; runs until stopped (Ctrl+C)."""
    url = server.running_url() if show else None
    if url:                                   # the background service already serves it
        print(f"Pano: {url}")
        webbrowser.open(url)
        return
    httpd, url = server.make_server(use_llm=use_llm)
    print(f"Pano: {url}\nKapatmak için Ctrl+C.", flush=True)
    threading.Thread(target=server.run_daily, args=(use_llm,), daemon=True).start()
    if show:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def cmd_open(_args) -> None:
    serve()


def cmd_serve(_args) -> None:
    serve(show=False)


def cmd_install(_args) -> None:
    path = server.install()
    print(f"Arka plan servisi kuruldu: {path}")
    print(f"Pano hep açık: http://127.0.0.1:{server.PORT}/… (python3 -m radar open ile açılır)")
    print(f"Her gün {server.DAILY_HOUR:02d}:00'da ve panoyu her açtığında veriler yenilenir.")


def cmd_uninstall(_args) -> None:
    server.uninstall()
    print("Arka plan servisi kaldırıldı.")


def cmd_google(args) -> None:
    if args.off:
        google.disconnect()
        print("Google bağlantısı kaldırıldı.")
        return
    if not args.client and not args.login:
        print(f"Google: {'bağlı' if google.connected() else 'bağlı değil'}")
        return
    print("Tarayıcıda Google izin sayfası açılıyor (salt okunur: Gmail ve Calendar)…")
    google.connect(args.client)
    print("Bağlandı. Bundan sonra her yenilemede gönderdiğin mailler ve takvimin de dikkate alınır.")


def cmd_name(args) -> None:
    if args.name:
        chats.set_my_name(args.name)
    print(f"Adın: {chats.my_name() or 'ayarlanmadı (gruplarda sana sorulanlar bulunamaz)'}")


def cmd_confirm(_args) -> None:
    count = chats.confirm()
    print(f"Onaylandı. {count} sohbet hariç tutulacak; kalanlar okunabilir.")


def cmd_status(_args) -> None:
    path = chat_list_path()
    print(f"Sohbet listesi: {path if path.exists() else 'henüz oluşturulmadı'}")
    print(f"Hariç işaretli: {len(chats.marked_jids())}")
    print(f"Onay: {'verildi' if chats.is_confirmed() else 'bekleniyor (mesaj metni okunmaz)'}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="radar", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("chats", help="sohbet listesini oluştur/güncelle (mesaj metni okumaz)").set_defaults(run=cmd_chats)
    sub.add_parser("pick", help="tarayıcıda seçim ekranını aç (hariç listesi)").set_defaults(run=cmd_pick)
    rep = sub.add_parser("report", help="mesajları güncelle, raporu üret ve aç")
    rep.add_argument("--no-llm", action="store_true", help="Modele hiçbir şey gönderme")
    rep.add_argument("--no-open", action="store_true", help="panoyu açma, yalnızca verileri yenile")
    rep.set_defaults(run=cmd_report)
    sub.add_parser("open", help="panoyu son verilerle aç (WhatsApp'ı yeniden okumadan)").set_defaults(run=cmd_open)
    sub.add_parser("serve", help="panoyu tarayıcı açmadan sun (arka plan servisi bunu çalıştırır)").set_defaults(run=cmd_serve)
    sub.add_parser("install", help="arka plan servisini kur: pano hep açık, her gün 09:00'da yenilenir").set_defaults(run=cmd_install)
    sub.add_parser("uninstall", help="arka plan servisini kaldır").set_defaults(run=cmd_uninstall)
    goo = sub.add_parser("google", help="Gmail ve Calendar'ı salt okunur bağla")
    goo.add_argument("client", nargs="?", help="Google Cloud'dan indirilen OAuth istemci dosyası (JSON)")
    goo.add_argument("--off", action="store_true", help="bağlantıyı kaldır")
    goo.add_argument("--login", action="store_true", help="kayıtlı istemciyle izni yenile")
    goo.set_defaults(run=cmd_google)
    who = sub.add_parser("name", help="gruplarda sana nasıl hitap edildiğini kaydet")
    who.add_argument("name", nargs="?", help="adın (boş bırakırsan kayıtlı olanı gösterir)")
    who.set_defaults(run=cmd_name)
    sub.add_parser("confirm", help="hariç listesini onayla").set_defaults(run=cmd_confirm)
    sub.add_parser("status", help="durumu göster").set_defaults(run=cmd_status)
    args = parser.parse_args()
    try:
        args.run(args)
    except (SourceError, chats.NotConfirmed, google.GoogleError) as err:
        print(f"Hata: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
