# Интеграция PlayStation USB в t27: план reused-архитектуры

**Статус:** проект (doc only, код не писался).  
**Связано:** docs/PLAYSTATION_USB_RESEARCH.md (15 репо prior art).  
**Цель:** определить, как DualShock/DualSense (и опционально PS Eye) попадают в t27 pipeline как входные данные для training/inference на FPGA.

## 1. Рекомендуемая архитектура

| Слой | Компонент | Источник (prior art) | Роль |
|---|---|---|---|
| Input (RTL) | `usb_hid_host` core | nand2mario/usb_hid_host | Принимает DualShock/DualSense по USB, выдаёт HID события в t27 fabric |
| Input (host-side, фаза 2) | `ds4drv` / `DualSense-Windows` | chrippa/ds4drv, Ohjurot/DualSense-Windows | Парсинг USB HID report'ов на хосте, быстрая прототипизация |
| Отладка | `usb_sniffer` | ultraembedded/usb_sniffer | Снятие реального трафика контроллера до и во время написания host core |
| Inference | `hls4ml` / `FINN` | fastmachinelearning/hls4ml, Xilinx/finn | Train на ПК, инференс на FPGA; свой NPU не пишем |
| Видео (опц.) | `pseyepy` / `PS3EYEDriver` | bensondaled/pseyepy, inspirit/PS3EYEDriver | PS Eye как сенсор (UVC) |
| FPGA как устройство | `FPGA-USB-Device` | WangXuan95/FPGA-USB-Device | t27 торчит в хост-комп как камера/HID (альтернативная топология) |
| Ядро t27 | `.t27` specs + `t27c_lite.py` | внутреннее | Потребляет input/видео, выдаёт inference |

### Топология по умолчанию

```
DualShock/DualSense --USB--> usb_hid_host (FPGA fabric) --> .t27 pipeline --> inference output
                                    ^
                            отладка: usb_sniffer (сниффер трафика)
```

Альтернативно (фаза 2, хост-сторона): контроллер --USB--> хост (ds4drv) --> t27 через файл/сокет.

## 2. Интерфейсы (что t27 consume / output)

### Вход t27 (consume)

| Поток | Формат | Источник | Примечание |
|---|---|---|---|
| Controller events | HID report → нормализованные события (кнопки, стики, акселерометр) | `usb_hid_host` RTL или хост-сторона ds4drv | Граница: FPGA fabric -> `.t27` spec поток событий |
| Видео-фреймы (опц.) | Raw/YUYV кадры PS Eye | хост-сторона pseyepy или PCIe/MIPI на FPGA | Только если камера входит в scope |

### Выход t27 (produce)

| Поток | Формат | Потребитель | Примечание |
|---|---|---|---|
| Inference result | Квантованные тензоры / метки классов | Внешний контроллер / хост | Через hls4ml/FINN скомпилированную сеть |
| Telemetry | События конвейера (latency, dropped packets) | Логи + `.t27` reporter | ESTIMATE/MEASURED метки по доказательной схеме |

## 3. Фазированный план

| Фаза | Что делать | Критерий завершения |
|---|---|---|
| 1. Документация | Research doc + этот план в репо; зафиксировать интерфейсы и риски | Оба .md закоммичены |
| 2. Input-канал (host-side) | Поднять ds4drv / DualSense-Windows, подать события в `.t27` pipeline как тестовые векторы | DualShock события проходят через t27 pipeline без vacuous passes |
| 3. Отладка трафика | usb_sniffer: снять реальный USB трафик DualShock, сверить с report-таблицами ds4drv | Зафиксирован дамп трафика, расхождения нулевые |
| 4. Input-канал (RTL) | Внедрить `usb_hid_host` под t27 fabric (Verilog из `.t27` specs) | Ядро синтезируется через yosys, чисто по G5 (byte-identical) |
| 5. Inference | hls4ml / FINN: обучать на ПК, деплоить на t27 FPGA target | Инференс работает на реальном железе, метка MEASURED |
| 6. Видео (опц.) | PS Eye → t27 (через pseyepy или полностью на FPGA) | Кадры камеры доходят до inference слоя |

## 4. Риски и блокеры

| Риск | Митигация | Метка |
|---|---|---|
| Консоль (PS4/PS5) по USB — closed ecosystem | Не брать в scope; только контроллер и камера | BLOCKED |
| hls4ml/FINN заточены под Xilinx Vivado/HLS, не под t27-тулчейн | Адаптация компилятора — отдельная задача; начинать с BNN-PYNQ (маленькие модели) | ESTIMATED |
| Ресурсы FPGA не хватают на сеть + USB host одновременно | Начинать с квантованных / бинарных сетей (BNN) | TARGET |
| Нет реальной платы с USB PHY под рукой | Фаза 2 делается на хост-стороне (ds4drv) без FPGA USB | SUSPECT |
| usb_hid_host не покрывает DualSense-специфичные report'ы | Сверять по дампу usb_sniffer + таблицы ds4drv/DualSense-Windows | SUSPECT |

## 5. Что НЕ входит в этот план

- Связь с живой консолью PS4/PS5 по USB (blocked, закрытая экосистема).
- Обучение (training) на самой FPGA — только инференс; training остаётся на ПК.
- RTOS/драйверы ядра ОС — только userspace (ds4drv) или RTL.

## 6. Доказательства (честь репо)

- Все 15 репо проверены через GitHub API под аккаунтом gHashTag; звёзды MEASURED на момент поиска.
- Нет выдуманных ссылок и нет заявлений «работает», не подкреплённых artefact'ом.
- Любая цифра (ресурсы FPGA, latency) без committed artefact — ESTIMATED или TARGET, не MEASURED.
