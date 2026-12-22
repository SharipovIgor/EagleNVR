# Eagle AI NVR 4.1.0

Кнопка FPS / kbps управляет статистикой видео и списка каналов. Показания относятся к входящему видео. Для ONVIF Media v1 в Encoding доступны параметры FPS, битрейта и ключевых кадров в пределах, объявленных устройством. Другие функции NetSDK на таких камерах отключены.

## Просмотр камер и учётная запись

В Monitor → Live View выберите Auto или значок сетки 2×2, 4×4 или 8×8. Если камер больше, листайте страницы кнопками под видео, клавишами ← и → или горизонтальным свайпом. Для пяти камер в сетке 2×2 на первой странице видны четыре, на второй одна. Двойной щелчок разворачивает камеру. Чтобы вернуться к сетке, дважды щёлкните ещё раз. Браузер запоминает раскладку для каждого пользователя.

Панель запрашивает видео только для видимых ячеек. Общий предел предварительного просмотра для всех зрителей составляет 64 потока. Работа с 64 каналами проверена на имитации. Для большого числа реальных камер проверьте нагрузку на процессор и память и используйте Sub.

Вверху рядом с часами указано имя пользователя. Нажмите на значок профиля, чтобы увидеть учётную запись и роль. Администратор открывает управление пользователями через Users & Permissions.

## Поиск и подключение камер

Откройте Home → Operation → Device Manager → Search cameras. В результатах остаются новые камеры с ответом ONVIF или узнаваемым описанием NetSDK. Зарегистрированные устройства исключаются по адресу и известному MAC. Адреса без подтверждения типа устройства не показываются. Камеры с отключённым обнаружением можно добавить через Manual Add. В поле Connection можно указать Ethernet или Wi-Fi, если камера не сообщает тип интерфейса.

В режиме Auto протокол определяется по ответу устройства. Можно выбрать ONVIF или NetSDK вручную. Используйте учётную запись камеры. Пароль при отказе автоматически на другой протокол не передаётся. RTSP выбирается при ручной регистрации и не меняет сетевые параметры.

При выборе камеры в другой подсети проверьте её MAC и нажмите Read camera. Укажите свободный IP, маску и действительный шлюз сети камер. Apply IP меняет только адресацию. Apply IP & register дополнительно проверяет видео и создаёт канал. Если прошивка требует перезапуска, перезапустите камеру и повторите поиск. Если видео не прошло проверку после смены IP, камера может остаться на новом адресе. Непроверенный канал не создаётся.

Для разных подсетей нужен один физический сегмент и поддержка NetworkManager на Linux. В пределах CAMERA_DISCOVERY_NETS (сети /24…/30 через запятую) после ответа по MAC регистратор при необходимости временно добавляет один свободный адрес /32 на интерфейс камер. Приложение не меняет постоянный профиль или маршрут управления. В контейнере без NetworkManager подключите соответствующую сеть на хосте заранее. Поддерживаются HTTP ONVIF Device/Media v1 с UsernameToken, IPv4 и RTSP. Поддержка смены IP зависит от прошивки и прав учётной записи. В режиме NetSDK доступны только совместимые модели. Регистрация выбирает один видеоканал из предоставленных профилей.


## Установка и запуск

Linux x86_64, Python 3.10+, FFmpeg и FFprobe, OpenSSL, python3-cryptography, python3-yaml, openssh-client, iproute2, iputils-ping и util-linux. Для локального поиска нужен arp-scan с правами, необходимыми вашей сети. Запускайте проект от отдельного непривилегированного пользователя.

- Обновление Camera Gateway 3.2.2, 3.3.0 или Eagle 4.0.x, запущенного через launch.sh. Распакуйте архив отдельно. Из новой папки выполните `./upgrade.sh` от владельца проекта. Можно передать путь к прежнему каталогу. Проверка без записи выполняется через `./upgrade.sh --check /путь/к/camera-gateway`. Скрипт проверяет исходники, оба PID и права, сохраняет изменяемые файлы в .before-eagle-*, перезапускает оба компонента и проверяет HTTPS и медиасервер. Возможен короткий перерыв. При ошибке запуска он возвращает файлы и запускает прежние процессы. Настройки и архив видео не переписываются.
- Для собственного менеджера служб остановите старые компоненты, выполните `./upgrade.sh --files-only /путь/к/camera-gateway`, затем запустите из каталога проекта ./start.sh и python3 -u web.py через тот же менеджер. Для управляемого запуска без systemd достаточно `./launch.sh`.
- Новая установка с готовыми зависимостями запускается через `./install.sh`. Первый логин admin. При первом запуске поле текущего пароля пустое. Для удалённой настройки понадобится одноразовый код из .setup-code. Задайте пароль до начала работы. Существующие аккаунты сохраняются. WEB_ALLOWED_NET задаёт сеть управления (исходно 192.168.0.0/20), CAMERA_NET задаёт сеть камер (172.20.14.0/24). Укажите свои сети до первого запуска. Архив исходников не содержит учётных записей, ключей или списка камер.
- Открывайте https://имя-регистратора:8443/ по локальному DNS или IP. Установите доверенный сертификат для этого адреса в tls/server.crt и tls/server.key. Защитите ключ правами 0600. В панели нажмите Install app. На iPhone в Safari используйте «Поделиться» → «На экран Домой», на Android — пункт установки в меню браузера. Для видео и управления нужно сетевое подключение. Оформление и иконки в SVG, интерфейс работает без CDN.
- Установка отдельной службы обновлений ОС выполняется один раз по желанию на хосте Debian с systemd. Из доверенной распакованной версии выполните `sudo sh updates/install-service.sh "$(id -u)"` от имени владельца веб-процесса. Установка NVR сама не меняет права sudo, SSH, пакеты или службы ОС. Описание WebSSH и обновлений находится в README-RU.md.

## Видео и AI

В System Configuration → Network Configuration → RTSP Server общий переключатель управляет доступом к TCP 8554. На каждом канале переключаются оба потока. Настройки каналов сохраняются даже при отключенном сервере. Внутренняя передача на 18554 и служебная проверка на 19987 работают только внутри хоста. Не открывайте эти порты наружу. Запись, просмотр и AI независимы от публикации. При обновлении остаются правила чтения authInternalUsers из mediamtx.yml. После чистой установки разрешено только локальное чтение и публикация выключена. Для внешних клиентов задайте в mediamtx.yml явные разрешения read для нужных адресов. Удалённую публикацию панель не разрешает.

Подключите диск или NAS средствами ОС. Проверьте фактическое монтирование и запись от имени NVR, затем зарегистрируйте существующий каталог, например `python3 eaglectl.py volume NAS /mnt/nas/eagle`. Сохраните созданный маркер .eagle-volume. В Recording & AI выберите том, каналы записи, детектор, классы и порог. При исчезновении маркера или остатке менее 256 МиБ новая запись приостанавливается. Запас диска и доступность NAS нужно контролировать отдельно. Одновременно активен один том для видео и событий.

Запись хранится сегментами fMP4 примерно по минуте в EagleAI/video. Срок 0 отключает автоматическое удаление. Положительное число дней включает очистку старых видео. События EagleAI/events и резервные копии не удаляются автоматически. В Playback и AI Events доступны просмотр и загрузка завершённых сегментов. Поддержка HEVC зависит от браузера. Viewer имеет доступ к прямому эфиру, Operator также к архиву, Admin управляет системой.

Для AI в исходной установке выполните `./setup-ai.sh` (нужен python3-venv и доступ к PyPI). По умолчанию AI выключен. Детектор SSD MobileNet V2 обрабатывает один кадр в секунду дополнительного потока. События одного класса на канале объединяются за 15 секунд. Доступны CPU и Coral USB/PCI. Для Coral необходимы libedgetpu.so.1, драйвер и доступ процесса к устройству. Приложение не включает автоматическую подмену Coral на CPU. Модуль пока не реализует трекинг, зоны и полную функциональность Frigate.

## Восстановление после потери ВМ

1. В Backup & Restore введите текущий пароль администратора и отдельную длинную фразу восстановления (от 12 символов). Экспортируйте файл .eagle на независимый носитель. Сохраните фразу отдельно. Расписание на зарегистрированном томе поддерживает интервалы 1, 6, 12 и 24 часа. Первая копия создаётся сразу. Не храните единственный экземпляр внутри ВМ.
2. На новой ВМ установите зависимости, распакуйте релиз, смонтируйте тома и выполните из чистой папки `./restore.sh /mnt/nas/backup.eagle`. После ввода фразы настройки восстанавливаются и оба процесса запускаются. Если путь того же тома изменился, зарегистрируйте его повторно под тем же именем. Для замены существующих настроек сначала остановите сервисы и явно добавьте --replace. Проверка без записи — `python3 eaglectl.py verify /путь/к/backup.eagle`. Экспорт из терминала — `python3 eaglectl.py export /путь/к/backup.eagle`.
3. На уже работающем сервере панель показывает состав копии до подтверждения. Восстановление с изменёнными доверенными профилями SSH, сетевыми параметрами или путями томов выполняйте локально. Предыдущее состояние сохраняется в .eagle-rollback с той же фразой.

В копию входят камеры, зашифрованные пароли устройств и ключи их расшифровки, пользователи с хешами паролей, настройки панели, NTP, TLS, профили WebSSH, RTSP, тома, AI, запись и расписание. Шифрование Fernet, ключ выводится через scrypt. Для автоматической записи производный ключ хранится в eagle-schedule.json с режимом 0600. Берегите саму папку NVR. Архив не переносит видеоматериалы, события, ОС, сетевую конфигурацию хоста, монтирования, драйверы, системные ключи SSH и прошивку камер. Их готовят отдельно.

## Контейнер

Compose использует Linux amd64, UID 1000, постоянный том /config и заранее существующий каталог данных. Для доступа к камерам должны работать маршруты контейнера. Обнаружение устройств по локальной сети может потребовать отдельной сетевой настройки. Не передавайте в контейнер сокет Docker или root-доступ к хосту.

```sh
export EAGLE_MEDIA=/mnt/nas/eagle
docker compose up -d --build
docker compose exec nvr python3 eaglectl.py volume NAS /media/eagle
```

Для восстановления из файла внутри подключённого каталога до первого запуска выполните `docker compose run --rm --build nvr restore /media/eagle/backup.eagle`. Укажите WEB_ALLOWED_NET и CAMERA_NET для своей сети. Для аппаратного ускорения нужно отдельно предоставить устройство и библиотеку в образе. В контейнере пакеты обновляются пересборкой образа.

## Проверка и лицензии

`python3 -B -m unittest -q test_panel test_maintenance test_eagle` запускает изолированные проверки. Входящие в поставку модели SSD MobileNet V2 COCO, вариант Edge TPU и метки взяты из https://github.com/google-coral/test_data (Apache 2.0, eagle/models/LICENSE). MediaMTX v1.22.1 для Linux amd64 поставляется с bin/LICENSE-mediamtx. Лицензии xterm.js и websockets находятся в webssh.

## Версия 4.1

Monitor → Channels открывает список каналов. Настройки OSD в Device Manager относятся только к экрану Live View. Для ONVIF доступны функции, которые реализованы прошивкой. После смены статического адреса при необходимости перезапустите камеру и подтвердите новый адрес через Reconnect. Веб-просмотр сохраняет размеры кадра, используя JPEG с ограничением частоты. Для просмотра архива используется текущий том Recording.

В Recording выберите Mounted disks. Зарегистрируйте доступную для записи точку монтирования под отдельным именем, проверьте полный путь и только затем сохраняйте настройки каналов. При регистрации создаётся файл .eagle-volume. Для контейнера пробросьте отдельный том, например в /recordings. Также поддерживаются подкаталоги /mnt, /media, /srv, /data, /storage и /run/media. Старые записи не переносятся.

Find NAS выполняет поиск SMB и NFS через avahi-browse. Если сервер не публикует объявлений mDNS, добавьте ресурс в системный fstab на хосте. Кнопка Connect работает только для записей fstab, которые разрешено подключать процессу панели. Учётные данные SMB хранятся на хосте. Для контейнера монтируйте ресурс на хосте и передавайте каталог внутрь.

AI Settings управляет локальным детектором. Опциональная сводка GPT требует переменной OPENAI_API_KEY в окружении веб-службы. EAGLE_GPT_MODEL задаёт модель, по умолчанию gpt-4.1-mini. Только по подтверждению администратора передаются агрегированные количества обнаружений по категориям за последние 24 часа. Запрос тарифицируется отдельно. Ключ в архив настроек не входит.

### Интерфейсы и DHCP

На хосте настройте теги 802.1Q и адреса, на коммутаторе разрешите соответствующие VLAN. Выберите в Network Configuration → VLAN & interface roles различные логические интерфейсы с разными подсетями. Камеры должны маршрутизироваться напрямую. RTSP привязывается к основному адресу выбранного интерфейса, адрес веб-панели не меняется. Automatic возвращает предыдущую конфигурацию. После переноса на другой хост проверьте имена интерфейсов. Для изменения адреса самой ОС на неподдерживаемом хосте используйте его сетевой менеджер.

DHCP выключен по умолчанию. Предпросмотр проверяет диапазон, исключает адреса зарегистрированных камер и сети управления и выхода. Проверьте отсутствие других серверов и статических адресов. Только администратор хоста может явно запустить временную службу через eagle-host.py dhcp с показанными аргументами. Предварительно используйте проверенную копию скрипта и system_network.py в каталоге, доступном для изменения только root, и передайте --data с путём к конфигурации. Переменная CAMERA_NET должна соответствовать сети камер. Остановка — systemctl stop eagle-camera-dhcp. Повторный запуск требует проверки оставшегося файла /etc/eagle-camera-dhcp.conf. Проект не включает автозапуск DHCP.

### Linux

Локальные аккаунты работают независимо от Linux. При изменении чужого пароля требуется текущий пароль этого пользователя и подтверждение администратора. Выбирайте длинную уникальную парольную фразу. Локальные аккаунты имеют приоритет при совпадении имён.

Для предварительного просмотра создания системных идентификаторов выполните python3 eagle-host.py users. Ключ --apply доступен администратору хоста. Используйте проверенную копию под управлением root и --data с каталогом проекта. Новые записи создаются заблокированными, без shell и sudo. Существующие системные пользователи не меняются. Автоматического удаления Linux-пользователей нет.

Для общего входа через Linux администратор хоста отдельно настраивает выделенный saslauthd с PAM, сокетом /run/eagle-saslauthd/mux, доступным только веб-службе и root, и профилем /etc/pam.d/eagle-nvr. Файл /etc/eagle-nvr/pam-users.json и каталог должны принадлежать root без записи для группы и прочих. Пример содержимого — {"observer":"viewer"}. Допустимые роли — admin, operator, viewer. Требуется HTTPS. Системные пароли меняются только в ОС. Вход Linux не предоставляет shell или sudo через VMS. Учитывайте повторные проверки HTTP Basic на каждом запросе. Не активируйте Linux-вход для root до проверки PAM и запасного доступа.

### Security Center

При открытии проверки обновляется просроченный кэш Debian Security Tracker (24 часа). На производных дистрибутивах проверяйте исправления поставщика. В отдельных записях могут быть отличия версий, кандидаты не подтверждают наличие уязвимости. Файл cve-report.json содержит результаты по исходным пакетам dpkg. Сторонние двоичные файлы, прошивки камер, модели и зависимости вне dpkg не покрыты. Список пакетов никуда не отправляется.

### Диски

Host disks показывает диски, доступные операционной системе регистратора. В контейнере видны только предоставленные устройства и тома. Перед регистрацией проверьте модель и ёмкость. Предложение ext4 не форматирует носитель. Для уже существующей файловой системы применяется udisksctl, если хост разрешает подключение. Запись настраивается отдельно.

### WebRTC and local recognition (dev.2)

Live Monitor uses one MediaMTX and WebRTC by default. The grid selects substream
and zoom requests main, keeping the previous video visible until replacement
frames arrive. No MJPEG or FFmpeg HTTP audio is requested in this mode. This
does not change recorded MP4 playback or the server's AI frame sampling.
Use a trusted HTTPS panel certificate and permit UDP 8189 to the recorder
from the viewing LAN. For broad browser compatibility use H.264 without
B-frames (baseline or compatible equivalent); AAC-only audio is not sent by
WebRTC, and Opus/G.711 support depends on source and browser. Direct LAN is the
target; remote VPN/NAT/ICE setups need separate verification.

Faces and license plate text are enabled by default for channels where AI
Detection or AI-triggered recording is already enabled, with writable event
storage. They use the main stream. The AI Events Result column shows an enrolled
name, Unknown face, or OCR text. Profiles use local embeddings only; enroll only
with the person's permission and protect the gallery file. With the same
account that runs Eagle, from the installation directory:

    .ai-venv/bin/python -m eagle.recognition enroll "Name" /path/to/portrait.jpg
    .ai-venv/bin/python -m eagle.recognition list
    .ai-venv/bin/python -m eagle.recognition remove "Name"

No portrait is retained by enrollment. A removed profile is no longer matched
but does not erase prior records. Faces and OCR remain on-box; the gallery is
excluded from distributable archives and normal config backups. Archive it
separately only using protected storage. No real plate is inferred unless two
frames agree; do not treat face matches or OCR results as verified identity.
Real camera accuracy varies with geometry, distance, light, and plate styles.

The fresh Debian LXC install provisions OpenCV, OpenVINO, Tesseract English,
YuNet/SFace, and the license plate detector. Model fetches are checksum checked;
installation needs network access to the upstream model hosts. This build has
not been deployed over a running recorder. Rollback mode may be set to
EAGLE_MEDIA_MODE=legacy in eagle-env.json or the service environment, consistently
for both web and media services, followed by an intentional maintenance restart.

### AI Events identities (dev.3)

Use **AI Events → Face & vehicle library** as an administrator. Select a
recent Face event, verify the exact portrait and consent, then save its
name (choose an existing name to add an additional sample). Select a
License plate row to give its number a vehicle name and optional note.
Earlier plate events also resolve by number; older Face events without a
sample cannot be retroactively enrolled. An event crop is local, available
for up to 48 hours, and the first enrolled crop becomes the profile portrait.
Profiles, crops, and aliases are not included in the distribution archive.

Hover a Face or License plate row for its crop and name. Hover a Person
or vehicle row for related recognition only when one face/plate event is
nearby on the same channel and inside the detected object in the image;
that card is a suggested association, not proof. Clicking works on mobile.
Look under **Pet** for animal species such as dog, cat and bird; not all
species or night conditions are covered. The face/number editor and
thumbnails require an administrator on HTTPS.

### Original archive playback (dev.4)

Clicking an event opens the full recording at the event timestamp in AI Events
and Playback. The event timestamp button returns the preview to that position.
Export downloads the full original recording. The old five-second encoder was
removed; its former HTTP endpoint now returns 410. Opening Playback does not
prefetch a recording before the user selects one. Older recordings with
browser-incompatible audio may still take time on first open while their audio
is converted for the browser; the video is not re-encoded and the download
keeps the original bytes.

### Coral Edge TPU (dev.5)

Fresh installations default to Auto for object detection. An accessible
Coral PCIe/M.2 or USB device must pass a real model invocation before it
is used. If both are absent or initialization fails, Auto uses CPU.
Existing explicit CPU configurations are unchanged. See coral/README.md
for the included model, checksums, host driver source, runtime terms,
per-device Proxmox mapping, and the real-hardware verification command.

### Personal WebSSH and updates (Eagle AI NVR 1.0)

An explicit existing Linux account must be enrolled in Eagle before using
WebSSH. On a fresh Debian LXC, pass EAGLE_LINUX_ADMIN with the name of an
existing personal account, or run host/install-login.sh as root with the Eagle
web service user and the approved Linux administrator's name. The service
account itself must not have a login shell. The first WebSSH visit generates a
personal key; authorize the displayed public key once in that Linux account
using its normal SSH administration. Revoke retires the private key in Eagle
and closes its terminal; remove the public key from Linux as well. Never copy
SSH state from one installation into a source release.

The updates screen lists Debian packages separately from Eagle releases.
Debian upgrades remain manual and may restart services. Eagle polls the
pinned GitHub Releases feed and only presents release links in this checkout.
Installation, rollback, and Linux WebSSH on a fresh Proxmox LXC still need
acceptance testing on the target container.

### Region & Language

Open Settings → Region & Language. The recorder has one regional policy shared by
the UI and local recognition. It stores a region, IANA timezone, date format,
regional locale and 12/24-hour format. The configured civil time is used by
recording and alarm schedules and by event/archive date search, including DST.
Recording timestamps remain UTC. On Proxmox LXC the host owns the real system
clock; the application does not step that clock.

The plate recognition pipeline reads this same region and selects a candidate
geometry filter, character set and OCR language. North America and Europe use
Latin OCR; China uses Simplified Chinese plus English, including the civilian
province-prefix format. Universal is the compatibility default. The included
OpenVINO plate detector was trained for Chinese barrier-camera use, so a
region-specific geometric candidate fallback is used inside the vehicle ROI.
Two distinct recorded frames must agree. These profiles are not a guarantee of
real-world recognition accuracy, and specialized, non-Latin European and
multi-row plate formats still need broader field validation. The Chinese
Tesseract language package is installed by the fresh LXC installer.

The UI language is independent of the recognition region and is saved locally in
the browser. English, Russian, Ukrainian, Spanish, German, French and Simplified
Chinese are available; untranslated messages fall back to English. Data such as
camera names, IP addresses, usernames, plate strings, event records and logs is
not sent to a translation service or translated as UI chrome.

The recorder's NTP service synchronizes with an upstream server and serves
cameras on the camera network. Newly registered cameras default to Eagle NVR
synchronization; an existing explicitly configured custom server is not
silently replaced. On Proxmox LXC, chrony runs without stepping the shared clock;
the Proxmox host must itself be synchronized. The Security and Backup & Restore
destinations are standalone Administration tiles.

### Smart Search

The AI Events **Smart Search** dialog accepts a description and recorder-local
date, then searches the existing event index (object types, camera, time,
recognized plate text, and stored descriptions). With **AI & Event → Semantic
Analysis** configured and enabled, the existing model/provider can interpret the
query into validated filters. Only the query text is sent to the provider for
this explicit action; footage and event metadata remain local. With no model,
or if a request fails, a lightweight local query parser is used and the mode
is shown alongside the event count. Search does not decode old recordings or
infer attributes that have not been stored; visual details such as color require
existing semantic descriptions. No additional API key or model configuration
is required.
