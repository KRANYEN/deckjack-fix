# DeckJack Fix

**[SteamOS #1593](https://github.com/ValveSoftware/SteamOS/issues/1593) için topluluk tarafından geliştirilmiş geçici bir çözüm. Steam Deck'te Oyun Modu'ndayken ses tuşları bazen 3,5 mm kablolu kulaklığın sesini değiştirmiyor.**

> **Bu resmî bir düzeltme değildir.** Valve tarafından yapılmadı, onaylanmadı ve desteklenmiyor. Sorunu dışarıdan dolanarak giderir. Valve asıl hatayı düzelttiğinde gerek kalmaması beklenir. Kullanım riski size aittir ([LICENSE](LICENSE)).

> **Durum: beta (v0.1.0-beta).** Yalnızca tek bir Steam Deck OLED'de test edildi; Steam Deck LCD doğrulanmadı. Geri bildirim ve test raporlarınızı bekliyoruz.

[English README](README.md)

## Sorun

3,5 mm girişe kablolu kulaklık takılı. Varsayılan çıkış doğru biçimde *Headphones* ve oyun sesi oradan geliyor. Ama fiziksel ses tuşları, bazen de Hızlı Erişim kaydırıcısı, kulaklığın yerine dahili **hoparlörün** sesini değiştiriyor. Kaydırıcı hareket ediyor ama duyduğunuz ses değişmiyor.

Test cihazında Steam istemcisinin ses günlüğü (`~/.local/share/Steam/logs/steamui_audio.txt`) ve PipeWire çıkış ses düzeyleri bunu doğruladı: her basış hoparlörü değiştirdi, kulaklık hiç değişmedi. Sorun bazı oyunlar açıldıktan sonra, kulaklık çıkarılıp yeniden takıldıktan sonra ve USB DAC çıkarıldıktan sonra görüldü.

## Nasıl çalışır

Küçük bir Python betiği **systemd kullanıcı servisi** olarak çalışır. Root gerekmez. Sistem dosyalarına, PipeWire ve WirePlumber ayarlarına dokunmaz. Yalnızca `pactl subscribe` olaylarını dinler. Yalnızca **varsayılan çıkış dahili kulaklıkken ve jak kulaklığın takılı olduğunu bildirirken** devreye girer:

1. **Önleyici dokunuş:** Kulaklık etkin hâle gelince (servis açılışı, jak takılması, varsayılanın kulaklığa dönmesi) kulaklık sesini 1/65536 düşürüp hemen geri alır. Test cihazında Steam genellikle en son değişen çıkışa bağlandı. Bu yüzden ses tuşları çoğunlukla kulaklıkta kalıyor.
2. **Değişim aktarımı (yedek yol):** Hoparlör sesi yine de değişirse yalnızca *fark* kulaklığa eklenir: `kulaklık += yeni_hoparlör − eski_hoparlör`.
   - Azalmalar tam uygulanır.
   - Artışlar olay başına yaklaşık bir Steam adımıyla (≈%5) sınırlıdır ve %100'ü aşmaz. Bu yüzden dışarıdan gelen büyük bir hoparlör değişikliği (ör. bir karıştırıcıdan) kulaklığı en fazla bir adım yükseltir.
   - Hoparlörün sessize alınması aktarılır. Sessizden çıkma yalnızca kulaklığı DeckJack Fix sessize aldıysa aktarılır.
   - Kulaklık yeni etkin olduğunda ve hoparlör çıkışı yeniden oluşturulduktan sonraki 1,5 saniyede aktarım yapılmaz, çünkü o sırada yalnızca kayıtlı düzey geri yükleniyor olabilir.

   Kulaklık sesi değişince Steam yeniden kulaklığa bağlanır.

Etkin çıkış başka bir şeyse (hoparlör, USB DAC, Bluetooth, HDMI) hiçbir şey yapmaz. Her kullanıcı için tek kopya çalışır (`$XDG_RUNTIME_DIR` içinde kilit dosyası).

Çıkışlar modele özgü adlarla değil, aynı ses kartındaki UCM port adlarıyla (`[Out] Speaker`, `[Out] Headphones`) tanınır.

## Uyumluluk

| Yapılandırma | Durum |
|---|---|
| Steam Deck OLED, SteamOS 3.9.8 (kararlı), Steam istemcisi kararlı, PipeWire 1.6.8, WirePlumber 0.5.18, Oyun Modu | **Test edildi** ([TEST-RESULTS.md](TEST-RESULTS.md)) |
| Steam Deck LCD | **Test edilmedi.** SteamOS'un LCD UCM profili (`acp5x`) aynı `Headphones` / `Speaker` aygıtlarını tanımladığı için algılamanın çalışması *beklenir*. Lütfen sonucunuzu bildirin. |
| Diğer SteamOS sürümleri | Test edilmedi |
| Masaüstü Modu | Test edilmedi (hata Oyun Modu'nda bildirildi) |
| Steam Deck dışı cihazlar | Desteklenmiyor. Kurucu `--force` verilmedikçe kurmayı reddeder. |

Cihazınızda neyin algılandığını görmek için `python3 deckjack_fix.py --check` çalıştırın. Hiçbir şeyi değiştirmez.

## Kurulum

**Masaüstü Modu**'nda Konsole'u açın:

```bash
git clone https://github.com/KRANYEN/deckjack-fix.git
cd deckjack-fix
python3 deckjack_fix.py --check   # isteğe bağlı: algılamayı doğrular, bir şey değiştirmez
./install.sh
```

Sonra Oyun Modu'na dönün. Kurucu şunları yapar:

- root olarak çalışmayı reddeder,
- şunları denetler: `systemctl --user`, JSON destekli `pactl`, `python3 ≥ 3.8`, Steam Deck modeli ve beklenen çıkışlar,
- `~/.local/share/deckjack-fix/` ve `~/.config/systemd/user/deckjack-fix.service` dosyalarını kurar. Mutlak `XDG_DATA_HOME` ve systemd kullanıcı yöneticisinin `XDG_CONFIG_HOME` değeri dikkate alınır. Yollar yalnızca harf, rakam ve `. _ / + -` içerebilir.
- servisi etkinleştirip başlatır.

Yeniden çalıştırmak güvenlidir: değişmemiş dosyalar yeniden yazılmaz, servis yeniden başlatılmaz. Seçenekler: `--no-start`, `--force`.

**Kontrol:**

```bash
systemctl --user status deckjack-fix
journalctl --user -u deckjack-fix -f
```

## Kaldırma

```bash
~/.local/share/deckjack-fix/uninstall.sh
```

(ya da depodan `./uninstall.sh`). Servisi durdurup devre dışı bırakır, yalnızca kurucunun oluşturduğu dosyaları siler. Ses düzeyleri olduğu gibi kalır. İki kez çalıştırmak güvenlidir.

## Kurmadan denemek

```bash
python3 deckjack_fix.py --dry-run
```

Hiçbir ses düzeyini değiştirmeden ne yapacağını günlüğe yazar. Ctrl+C ile durdurulur.

## Bilinen sınırlamalar

[KNOWN-LIMITATIONS.md](KNOWN-LIMITATIONS.md) dosyasına bakın (İngilizce). Kısaca: Bu, kaynak kodu kapalı Steam istemcisi davranışı için geçici bir çözümdür. Önleyici dokunuş yanlış bağlanmayı her zaman önlemez. O durumda ilk basış hoparlör üzerinden gelir ve kulaklığa tek adım olarak aktarılır. Hoparlör zaten %0 ya da %100'deyse bir basış boşa gidebilir. Tek olayda birleşen birkaç hızlı ses açma basışı kulaklığı yalnızca bir adım yükseltir.

## Testler

```bash
python3 -m unittest discover -s tests -v   # mantık, algılama, servis akışı (ses sistemi gerekmez)
bash tests/test_install.sh                 # kurucu/kaldırıcı: geçici HOME ve sahte systemctl ile
```

## Gizlilik

Ağ erişimi, telemetri ya da veri toplama yoktur. Ses düzeylerini `pactl` ile okur ve ayarlar, systemd günlüğüne yazar.

## Lisans

MIT, [LICENSE](LICENSE). Valve Corporation ile bağlantısı yoktur. Steam ve Steam Deck, Valve Corporation'ın ticari markalarıdır.
