# ZeroRef Kurulum ve Deneme Rehberi

## ZeroRef nedir

ZeroRef, TI C2000 projelerindeki C kodunda hiç kullanılmayan veya yazılıp hiç okunmayan değişkenleri ve struct üyelerini bulup raporlayan bir komut satırı aracıdır. Kodu değiştirmez ve hiçbir şey silmez; yalnızca rapor üretir.

Bulduğu altı durum:

| Kural | Anlamı |
| --- | --- |
| unused-global | Global değişken hiç kullanılmıyor |
| write-only-global | Global değişkene yazılıyor ama hiç okunmuyor |
| unused-static | Static değişken hiç kullanılmıyor |
| write-only-static | Static değişkene yazılıyor ama hiç okunmuyor |
| unused-member | Struct üyesi hiç kullanılmıyor |
| write-only-member | Struct üyesine yazılıyor ama hiç okunmuyor |

CCS projesinin ayarlarını (include yolları, define'lar, build configuration'lar, C28x/CLA/CM çekirdeği) kendisi okur. Analiz için derleyiciye ihtiyaç duymaz.

## Gerekenler

Bilgisayarda olması gerekenler:

- Windows 10 veya 11 ve PowerShell (Windows'ta hazır gelir)
- Kurulum sırasında internet erişimi (GitHub ve PyPI). Analiz sırasında internet gerekmez.
- Denenecek proje için Code Composer Studio (CCS) ve C2000Ware. Bunlar ZeroRef için değil, projenin kendisi için gerekir; büyük ihtimalle zaten kuruludur.

Kurmanız gerekmeyenler: Python, Git, TI derleyicisi, LLVM/Clang, Visual Studio. ZeroRef ihtiyaç duyduğu her şeyi kurulumda kendisi getirir.

## Kurulum

Kurulum yaklaşık 5 dakika sürer. Bütün komutlar PowerShell'de çalıştırılır; açmak için Başlat menüsüne "PowerShell" yazın.

**Adım 1: uv'yi kurun.** uv, ZeroRef'i ve ihtiyaç duyduğu Python'u indirip kuran küçük bir araçtır. Yalnızca kurulumda ve güncellemede kullanılır.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Adım 2: PowerShell penceresini kapatıp yeniden açın.** Yeni komutlar ancak bundan sonra tanınır.

**Adım 3: ZeroRef'i kurun.**

```powershell
uv tool install https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
```

**Adım 4: Kurulumu kontrol edin.**

```powershell
zeroref --version
```

Çıktı `zeroref 0.1.0` olmalıdır. "zeroref tanınmıyor" hatası alırsanız `uv tool update-shell` komutunu çalıştırıp PowerShell'i yeniden açın.

**Adım 5: Küçük bir deneme yapın.** Aşağıdaki komutlar, kullanılmayan bir değişken içeren tek dosyalık bir proje oluşturup analiz eder:

```powershell
mkdir $HOME\zr-deneme; cd $HOME\zr-deneme
Set-Content -Path main.c -Value "int unusedGlobal;`nint main(void) { return 0; }" -Encoding ascii
zeroref init
zeroref analyze --lang tr
```

Beklenen çıktı:

```text
main.c:1:5: warning: 'unusedGlobal' global değişkeni hiç kullanılmıyor [unused-global]

bulgular: 1 (kesin: 1, belirsiz: 0)
```

Bu çıktıyı görüyorsanız kurulum tamamdır.

## Kendi CCS projesinde çalıştırma

**Adım 1: Projeyi CCS'te derleyin.** ZeroRef her projede tek bir build configuration'ı analiz eder, örneğin CPU1_RAM ya da CPU1_FLASH. Analiz edeceğiniz configuration'ı en az bir kez derleyin. SysConfig, `board.h` gibi dosyaları derleme sırasında configuration'ın klasöründeki `syscfg` alt klasörüne üretir ve ZeroRef bu dosyaları oradan okur. Derlenmemiş bir configuration eksik dosyalar yüzünden kısıtlı (degraded) analiz edilir.

**Adım 2: Ayar dosyasını oluşturun.** PowerShell'de projenin `.cproject` dosyasının bulunduğu klasöre geçin:

```powershell
cd C:\yol\workspace\projem
zeroref init --from-ccs .
```

Bu komut CCS ayarlarını okuyup aynı klasöre `zeroref.toml` dosyasını yazar. Ekrana gelen `warning:` satırlarını not alın; ne anlama geldikleri "Sorun çıkarsa" bölümündedir.

Projenin configuration'ları farklı derleniyorsa `init` hangisinin analiz edileceğini sorar. Örneğin CPU1_FLASH'ta fazladan bir `_FLASH` define'ı ya da başka dosyalar olabilir:

```text
projem: the build configurations differ. Which one should be analyzed?
  1) CPU1_RAM
  2) CPU1_FLASH
choice [1-2]:
```

Numarasını ya da adını yazıp Enter'a basın. Seçim `zeroref.toml` dosyasına `configuration = "CPU1_FLASH"` satırı olarak yazılır; diğer configuration'ı analiz etmek için bu satırdaki adı değiştirmek yeterlidir. Soru sorulmadan seçmek için `--configuration` ekleyin: `zeroref init --from-ccs . --configuration CPU1_FLASH`. Configuration'lar aynı derleniyorsa soru sorulmaz; ilki, yalnızca biri CCS'te derlenmişse o analiz edilir.

`init`, projenin kullandığı C2000Ware'i CCS'in ürünleri kurduğu `C:\ti` klasöründe ve onun bir alt klasöründe (örneğin `C:\ti\c2000`) arar. Bulduğu her ürün için `found C2000WARE 5.04.00.00 in C:\ti\c2000\C2000Ware_5_04_00_00` gibi bir satır yazar ve C2000Ware klasörünü `zeroref.toml` dosyasına kendisi ekler. Hiçbir ürün bulamazsa `no TI products found in C:\ti` yazar. Bu satırı görürseniz ya da C2000Ware başka bir yerde kuruluysa, kurulu olduğu klasörü ya da onun bir üst klasörünü verin:

```powershell
zeroref init --from-ccs . --product-root D:\ti
```

Daha önce oluşturulmuş bir `zeroref.toml` bu aramadan yararlanmaz. Dosyayı `zeroref init --from-ccs . --force` ile yeniden oluşturun; bu komut dosyaya elle yaptığınız değişiklikleri siler.

**Adım 3: Analizi çalıştırın.**

```powershell
zeroref analyze --lang tr
```

Her bulgu, derleyici uyarısı biçiminde tek bir satırdır. Son satır özettir: `bulgular: N (kesin: …, belirsiz: …)`.

**Adım 4: İsterseniz HTML rapor üretin.**

```powershell
zeroref analyze --format html --lang tr
start zeroref-reports
```

Rapor, komutun çalıştırıldığı klasördeki `zeroref-reports` klasörüne yazılır ve adını çalıştırıldığı tarih ile saatten alır, örneğin `zeroref-report_20261207_143015.html`. Böylece eski raporlar silinmez. İkinci komut bu klasörü açar; en yeni dosyayı açın. Komut, raporun tam yolunu da yazar (`rapor yazıldı: …`). Belirli bir dosya adı isterseniz `--output rapor.html` ekleyin.

HTML rapor, her bulgunun yanında ilgili kaynak kod satırlarını da gösterir. Bu nedenle kurum dışına gönderilmemelidir. Proje git ile tutuluyorsa raporlar depoya girmesin diye `.gitignore` dosyasına `zeroref-reports/` satırını ekleyin. Ayrıştırma hataları raporun başında "Hatalar ve uyarılar (N)" adlı katlanmış bir bölümdedir; açmak için başlığına tıklayın. Rapor bilgisayarın açık ya da koyu temasıyla açılır. Sağ üstteki "Koyu tema" ya da "Açık tema" düğmesi temayı yalnızca açık olan sayfa için değiştirir.

**Çift çekirdekli projeler** (CPU1, CPU2, CM): Projelerin ortak üst klasörüne geçin ve hepsini tek komutta verin: `zeroref init --from-ccs cpu1_projesi cpu2_projesi cm_projesi`.

## Raporu okuma

ZeroRef yalnızca raporlar; koddan hiçbir şey silmez. Her bulgu kesin ya da belirsizdir:

| Özetteki ad | Satırdaki etiket | Anlamı |
| --- | --- | --- |
| kesin | `[uncertain: …]` yok | Analiz edilen kodda sembolü kullanan yer yok. |
| belirsiz | `[uncertain: <neden>]` | Analiz edilmeyen bir kod sembolü kullanıyor olabilir; kaynaktan kontrol edilmeli. |

Belirsizliğin nedenleri:

| Neden | Anlamı |
| --- | --- |
| `inactive-mention` | Sembol derlenmeyen kodda geçiyor: atlanan bir `#ifdef` dalında ya da analiz edilmeyen configuration'ın kodunda. |
| `degraded` | Analiz kısıtlı; bazı dosyalar tam ayrıştırılamadı (aşağıya bakın). |
| `macro-generated` | Sembol bir makronun içinde tanımlanmış; adı makroyla üretildiği için kullanıldığı her yer görülemeyebilir. |

**Risk etiketi:** `[risk: <etiket>]`, bulgunun kesin ya da belirsiz olmasını değiştirmez. Sembolü kaldırmaya karar verirseniz önce neye bakmanız gerektiğini söyler:

| Etiket | Anlamı |
| --- | --- |
| `layout-sensitive(<neden>)` | Sembolün bellekteki yeri ya da düzeni önemli. Bir struct üyesini kaldırmak diğer üyelerin yerini değiştirebilir. Parantez içindeki neden bunun nedenini söyler, örneğin `union`, `bitfield`, `volatile` ya da `pointer-cast`. `section`, değişkenin ya da struct'ın `#pragma DATA_SECTION` ile belirli bir bellek bölümüne yerleştirildiği anlamına gelir; global değişkenlerde de görülür. |
| `volatile` | Değişkeni donanım ya da bir kesme okuyor olabilir. |
| `brace-elision`, `in-macro` | Struct sırayla verilen değerlerle başlatılıyor; üyeyi kaldırırsanız bu değerleri de düzeltmeniz gerekir. |
| `public-api` | Sembol, `zeroref.toml` dosyasındaki `public_api` ayarına giren bir dosyada; başka projeler kullanıyor olabilir. |

HTML raporda aynı bilgiler bulgunun başlığındaki etiketlerdedir; "Güven" ve "Risk" filtreleriyle bulgular seçilebilir.

**Kısıtlı analiz uyarısı:** Çıktıda `analiz KISITLI (DEGRADED)` satırı varsa bazı dosyalar tam ayrıştırılamamıştır ve bütün bulgular belirsiz sayılır. Nedeni neredeyse her zaman eksik bir header'dır. Çözümü "Sorun çıkarsa" bölümündedir.

**Analiz edilen configuration:** Birden çok configuration'ı olan bir projede özet satırından önce `projem derleme konfigürasyonu: CPU1_FLASH (analiz edilmeyen: CPU1_RAM)` gibi bir satır yer alır. HTML raporda aynı bilgi başlıktaki "Derleme konfigürasyonları" satırındadır. Analiz edilmeyen configuration'ın kodu derlenmez. Yalnızca orada okunan bir değişken, örneğin bir `#ifdef _RAM` bloğunda, yalnızca CPU1_RAM'in derlediği bir dosyada ya da yalnızca böyle bir dosyanın include ettiği bir header'da okunan, "kullanılmıyor" diye `[uncertain: inactive-mention]` etiketiyle raporlanır. Böyle bir bulguyu kontrol ederken diğer configuration'ı da düşünün.

**Değerlendirilemeyen semboller:** Ayrıştırma hatası olan bir dosyada ZeroRef iki tür kodu göremez: hatalı satırları ve türü tanınmayan alanların bütün kullanımlarını. Türün tanınmaması, örneğin `Uint16`'yı tanımlayan header bulunamadığında olur. Kullanımı bu yüzden görünmüyor olabilecek bir sembol bulgu olarak yazılmaz. Bulgulardan sonra bir `note:` satırında "değerlendirilemedi" diye listelenir:

```text
types.h:10:12: note: 'faultCounters_t' içindeki 'overVoltage' üyesi değerlendirilemedi: bildiriminde hata var (ör. türü tanınmıyor) [unused-member]
main.c:5:5: note: 'gScale' global değişkeni değerlendirilemedi: onu kullanıyor olabilecek kodda hata var [write-only-global]
main.c:24:32: note: 'gScale' burada, hatalı kodda kullanılıyor olabilir
```

Bu satırlar bulgu değildir: çıkış kodunu etkilemez ve baseline'a yazılmaz. Sayıları özet satırının sonunda yazar, örneğin `bulgular: 1 (…); değerlendirilemeyen: 5`. HTML raporda "Değerlendirilemeyen semboller" adlı katlanmış bir bölümde listelenir; açmak için başlığına tıklayın. Eksik header eklenip DEGRADED uyarısı kaybolduğunda bu semboller normal şekilde değerlendirilir.

**Raporu klasörlerle sınırlama:** Yalnızca bir klasördeki bulgular gerekiyorsa ya da eski kodun durduğu bir klasör rapora girmesin isteniyorsa `--include` ve `--exclude` kullanın:

```powershell
zeroref analyze --lang tr --include app --exclude app\legacy
```

`--include` yalnızca verilen klasörde ya da dosyada tanımlanmış sembolleri raporlar; `--exclude` verilen yerde tanımlanmış sembolleri rapordan çıkarır. İkisi de birden çok kez verilebilir ve yollar komutun çalıştırıldığı klasöre göredir. `*` içeren bir yol desen olarak okunur, örneğin `--exclude "*\legacy"`. Desen olmayan bir yol yoksa yazım hatası sayılır ve komut hata verir. `--include` ile verilen bir yolda analizdeki hiçbir sembol tanımlı değilse de komut hata verir, çünkü rapor boş kalırdı; `--exclude` için bu durumda yalnızca bir `warning:` satırı yazılır. Sınırlı bir raporda özet satırından önce `rapor kapsamı: dahil: app; hariç: app\legacy` satırı yer alır. Çıkış kodu yalnızca rapordaki bulgulara göre belirlenir.

Dışarıda bırakılan klasördeki dosyalar yine okunur, yani oradaki kullanımlar sayılmaya devam eder. Örneğin yalnızca `app\legacy` içinde okunan bir değişken, `--exclude app\legacy` ile de "kullanılmıyor" diye raporlanmaz. Bir klasör hiç okunmasın isteniyorsa (örneğin hiç derlenmeyen kod) `zeroref.toml` dosyasının başına `exclude = ["app/legacy/**"]` gibi bir satır ekleyin.

**Bilerek tutulan değişkenler:** Debugger'ın Expressions penceresinde izlenen ya da başka bir nedenle bilerek bırakılan bir değişken, kodda okunmadığı için doğru olarak raporlanır. Bunu susturmak için bildirimin satırına yorum ekleyin:

```c
uint16_t debugCounter;  // zeroref:keep
uint16_t lastFault;     // zeroref:keep(write-only-global)
```

İlki satırı bütün kurallardan korur, ikincisi yalnızca adı verilen kuraldan. Yorum tek başına bir satırdaysa altındaki satırı korur.

**Çıkış kodu:** Bulgu olduğunda `zeroref analyze` 1 çıkış koduyla biter. Bu bir çökme değildir; komutu otomatik derleme hatlarında (CI) kullanmak içindir.

## Sorun çıkarsa

Ekranda görülen mesaja göre yapılacaklar:

| Mesaj | Ne yapılmalı |
| --- | --- |
| `<yol>\.cproject: configuration <ad> uses an unsupported toolchain (...); only C2000 and Arm (TMS470) projects are supported` | `init`, adı geçen configuration'ın (örneğin Release) TI derleyici (toolchain) kaydını `.cproject` dosyasında bulamadı ve `zeroref.toml` dosyasını yazmadı. Parantez içinde bir derleyici adı varsa (örneğin `MSP430`), proje C2000 ya da Arm (TMS470) derleyicisiyle derlenmiyordur; ZeroRef bu projeleri desteklemez. Parantez içinde `none` yazıyorsa ZeroRef bu configuration'ın derleyici kaydını okuyamamıştır. `init` bütün configuration'ları okuduğu için `--configuration` ile başka birini seçmek bu hatayı geçmez. Çözüm: `.cproject` dosyasının bir kopyasını alın. CCS'te projeye sağ tıklayın, **Build Configurations → Manage...** penceresinde bu configuration'ı seçip **Delete**'e basın ve `zeroref init --from-ccs .` komutunu yeniden çalıştırın. Configuration'ı kullanmaya devam edecekseniz CCS'i kapatıp kopyayı geri koyun; `zeroref analyze` yalnızca `zeroref.toml` dosyasını okur. Configuration CCS'te sorunsuz derleniyorsa bu bir ZeroRef hatası olabilir; haber verin (bkz. "Geri bildirim"). |
| `the build configurations of <proje> differ in ...; choose the one to analyze with a line configuration = "..." under [[projects]]` | `zeroref.toml`, configuration seçimi gelmeden önceki bir ZeroRef sürümüyle oluşturulmuş. Mesajdaki `configuration = "..."` satırını `zeroref.toml` içinde `[[projects]]` bölümüne, ilk `[[projects.configurations]]` satırından önce ekleyin. Tırnak içine analiz etmek istediğiniz configuration'ın adını yazın. Dosyayı `--force` ile yeniden oluşturmak da olur, ama bu elle yaptığınız değişiklikleri siler. |
| `SysConfig output not found for <configuration>; build the project in CCS once ...` | Analiz edilen configuration'ı CCS'te derleyip `zeroref analyze` komutunu yeniden çalıştırın. |
| `the project uses CCS products (...); include paths and symbols they add were not imported` veya `${COM_TI_..._INCLUDE_PATH} is set by a CCS product and was not imported` | `init`, parantez içindeki CCS ürününü (örneğin C2000Ware ya da SysConfig) bu bilgisayarda bulamadı; ürünün eklediği include yolları aktarılmadı. Analiz bir header bulamazsa aşağıdaki satırlara bakın. |
| `CCS product C2000WARE <sürüm> was not found ...`, `... is installed in more than one folder ...` veya `the build configurations use different versions of a CCS product ...` | `init`, C2000Ware için hangi klasörün kullanılacağına karar veremedi. Bunun üç nedeni olabilir: projenin istediği sürüm kurulu değildir, aynı sürüm birden çok klasörde kuruludur ya da configuration'lar farklı sürümler ister. ZeroRef bir projenin bütün configuration'ları için tek bir C2000Ware klasörü kullanır. Mesajda kurulu sürümler varsa, `zeroref.toml` başındaki `[variables]` bölümünde her biri için `# COM_TI_C2000WARE_INSTALL_DIR = "..."` biçiminde bir yorum satırı hazırdır. Kullanılacak satırın başındaki `# ` işaretini silin; yalnızca bir satırı açın. Hiç kurulu sürüm yazmıyorsa ya da C2000Ware başka bir klasördeyse dosyayı `--product-root` ile yeniden oluşturun (bkz. "Kendi CCS projesinde çalıştırma", Adım 2). |
| `error: 'driverlib.h' file not found` ve `analiz KISITLI (DEGRADED)` | Eksik header. `init` çıktısında `found C2000WARE ...` satırı yoksa önce bir üst satırdaki adımı uygulayın. Hata hâlâ sürüyorsa dosyayı C2000Ware klasöründe arayın (örneğin Windows Gezgini ile `C:\ti\c2000` içinde). Bulunduğu klasörü `zeroref.toml` içinde **her** `[[projects.configurations]]` bloğunun `include_dirs` listesine ekleyin (örnek aşağıda). |
| `variable <AD> points to <yol>, which does not exist on this computer` | `zeroref.toml` başındaki `[variables]` bölümünde o değişkenin değerini bu bilgisayardaki doğru klasörle değiştirin. |
| `unresolved variables in zeroref.toml (define them in [variables] or in the environment)` | Listede adı geçen değişkeni `[variables]` bölümüne ekleyin, örneğin `AD = "C:/ti/c2000/C2000Ware_5_04_00_00"`. `COM_TI_C2000WARE_INSTALL_DIR`, C2000Ware'in kurulu olduğu klasördür. |
| `zeroref` komutu tanınmıyor | `uv tool update-shell` komutunu çalıştırıp PowerShell'i yeniden açın. |

**Eksik header klasörünü ekleme örneği.** `init`'in yazdığı satırlar kalır; yeni klasör listenin sonuna eklenir. Aynı ekleme her configuration bloğunda yapılır:

```toml
[[projects.configurations]]
name = "CPU1_FLASH"
core = "c28x"
include_dirs = [
    "${PROJECT_ROOT}",
    "C:/ti/c2000/C2000Ware_5_04_00_00/driverlib/f2838x/driverlib",
]
```

Yollarda ters bölü (`\`) yerine düz bölü (`/`) kullanın; ters bölü bu dosya biçiminde özel bir karakterdir ve dosyayı bozar. C2000Ware sürümü ve cihaz klasörü (f2838x, f28004x, f2837xd vb.) kendi kurulumunuza göre olmalıdır. Ekledikten sonra `zeroref analyze` komutunu yeniden çalıştırın; DEGRADED uyarısı kaybolmalıdır.

**uv kurulamıyorsa** (örneğin kurum izin vermiyorsa): python.org'dan Python 3.11 veya üstünü kurun. Kurulumda "Add python.exe to PATH" kutusunu işaretleyin. Sonra:

```powershell
py -m venv C:\zeroref
C:\zeroref\Scripts\pip install https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
C:\zeroref\Scripts\zeroref --version
```

Bu yolla kurulan ZeroRef `C:\zeroref\Scripts\zeroref` tam yoluyla çalıştırılır; kısa `zeroref` komutu için bu klasör PATH'e eklenmelidir.

**Bilgisayarın internet erişimi yoksa:** Haber verin; internetli bir bilgisayarda bütün bağımlılıkları içeren çevrimdışı bir kurulum paketi hazırlanabilir.

**Güncelleme:** Yayımlanan sürümler https://github.com/omernarcicegi/ZeroRef/releases sayfasındadır. Yeni bir sürümü kurmak için aşağıdaki komutta `v0.1.0` yerine o sürümün numarasını yazın:

```powershell
uv tool install --force --reinstall --refresh https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
```

## Geri bildirim

Kod paylaşmanız gerekmez. Şunları göndermeniz yeterlidir:

- `zeroref init` sırasında çıkan `warning:` satırları
- `zeroref analyze` çıktısındaki `file not found` satırlarında geçen header adları
- Çıktının son satırı (`bulgular: …`)
- Yanlış olduğunu düşündüğünüz bir bulgu varsa kural adı ve kısa nedeni (örneğin "bu değişken kesme rutininde okunuyor"). Değişken adını paylaşmak sakıncalıysa kural ve neden yeterlidir.

HTML rapor kaynak kod satırları, `zeroref.toml` ise proje klasörleri ve define'lar içerir. Bu iki dosyayı kurum dışına göndermeyin.
