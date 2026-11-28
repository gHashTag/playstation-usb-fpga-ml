# Prior art: PlayStation + USB + FPGA/ML

**Источник:** GitHub search, авторизованный аккаунт gHashTag, ноябрь 2026. Звёзды — MEASURED (GitHub API, время поиска). Все ссылки живые на момент проверки.

## Вывод кратко

| Гипотеза | Вердикт | Почему |
|---|---|---|
| Консоль PlayStation (PS4/PS5) как USB-источник данных | **Заблокировано** | Closed ecosystem; единственный prior art — эмуляция самой консоли на FPGA (pgate1), а не связь с живой консолью. Требует jailbreak; feasibility низкая |
| DualShock / DualSense по USB как input | **Реально** | Стандартный HID; есть готовые драйверы и RTL host-ядра |
| PS Eye (камера) как сенсор | **Реально** | UVC; открытые драйверы и init-последовательности регистров |
| USB host/device IP на FPGA | **Есть готовые кубики** | HID host core, USB 1.1 device core, Luna/ValentyUSB стеки |
| FPGA ML inference | **Готовые компиляторы** | hls4ml, FINN — train на ПК, инференс на FPGA; свой NPU не пишем |

---

## Таблица репозиториев (15 шт.)

### A. Прямые PlayStation-референсы

| # | Репо | ★ | Что делает | Mapping to t27 |
|---|---|---|---|---|
| A1 | [pgate1/PlayStation_on_FPGA](https://github.com/pgate1/PlayStation_on_FPGA) | 224 | Полный PSX (CPU/GPU/CD) на FPGA | Эмуляция консоли = отдельный мегапроект; **не наш путь**, только референс по масштабу |
| A2 | [nefarius/ScpToolkit](https://github.com/nefarius/ScpToolkit) | 3166 | Windows драйвер + XInput обёртка для DS3/DS4 | HID report-таблицы DualShock — можно заимствовать структуру отчётов |
| A3 | [chrippa/ds4drv](https://github.com/chrippa/ds4drv) | 1173 | Userspace DS4 драйвер для Linux (USB + BT) | Чистый Python-парсер протокола DualShock — **прямо переиспользуемо** на хост-стороне input-канала |
| A4 | [Ohjurot/DualSense-Windows](https://github.com/Ohjurot/DualSense-Windows) | 449 | API для PS5 DualSense по USB | Современный референс по USB HID отчётам DualSense (гаптики, триггеры) |
| A5 | [inspirit/PS3EYEDriver](https://github.com/inspirit/PS3EYEDriver) | 341 | Драйвер PS3 Eye (OSX/Windows, libusb) | Последовательности инициализации регистров камеры |
| A6 | [bensondaled/pseyepy](https://github.com/bensondaled/pseyepy) | 99 | Python-интерфейс к PS3 Eye | Готовый Python-хендлер камеры → захват видео в training/inference pipeline |

### B. USB-IP для FPGA (инфраструктура связи)

| # | Репо | ★ | Что делает | Mapping to t27 |
|---|---|---|---|---|
| B1 | [nand2mario/usb_hid_host](https://github.com/nand2mario/usb_hid_host) | 182 | Компактный USB HID host core: клавиатуры, мыши, геймпады | **Ядро находки:** готовый RTL host для DualShock/DualSense по USB → вход в t27 pipeline |
| B2 | [WangXuan95/FPGA-USB-Device](https://github.com/WangXuan95/FPGA-USB-Device) | 935 | USB 1.1 device core на 3 обычных IO: serial, camera, audio, HID | FPGA как USB-устройство (t27 торчит в хост-комп как камера/HID) |
| B3 | [ultraembedded/core_usb_host](https://github.com/ultraembedded/core_usb_host) | 103 | USB 1.1 host controller для мелких FPGA | Альтернатива / референс для host-стека |
| B4 | [greatscottgadgets/luna](https://github.com/greatscottgadgets/luna) | 1148 | Amaranth HDL фреймворк для мониторинга, хакинга и разработки USB устройств | Если нужен серьёзный host-стек или USB-анализ; сочетается с .t27-флоу |
| B5 | [im-tomu/valentyusb](https://github.com/im-tomu/valentyusb) | 140 | USB stack на LiteX | Лёгкая альтернатива LUNA |
| B6 | [circuitvalley/USB_C_Industrial_Camera_FPGA_USB3](https://github.com/circuitvalley/USB_C_Industrial_Camera_FPGA_USB3) | 1174 | Камера: MIPI CSI-2 → FPGA → USB3 UVC | Референс видео-тракта: сенсор → FPGA → инференс |
| B7 | [ultraembedded/usb_sniffer](https://github.com/ultraembedded/usb_sniffer) | 60 | USB 2.0 capture device (miniSpartan6+) | Отладка: снять реальный трафик DualShock до написания/проверки host core |

### C. FPGA ML pipelines (training / inference)

| # | Репо | ★ | Что делает | Mapping to t27 |
|---|---|---|---|---|
| C1 | [fastmachinelearning/hls4ml](https://github.com/fastmachinelearning/hls4ml) | 2225 | ML → HLS → FPGA inference | Путь «train on PC → infer on FPGA»: нейросеть из PyTorch/Keras в Verilog/HLS |
| C2 | [Xilinx/finn](https://github.com/Xilinx/finn) | 1099 | Dataflow-компилятор QNN inference на FPGA | Более продвинутый: квантованные сети в dataflow RTL |
| C3 | [Xilinx/BNN-PYNQ](https://github.com/Xilinx/BNN-PYNQ) | 705 | Binary / quantized NN на PYNQ | Простые квантованные модели на небольших FPGA — ближе к ресурсам t27 |

---

## Что переиспользовать как есть

1. **Input-канал (быстрый реальный путь):** DualShock/DualSense по USB → `usb_hid_host` (RTL) или, на стороне хоста, `ds4drv` / `DualSense-Windows` для парсинга HID report'ов. Protocol tables из `ds4drv` — готовые.
2. **Отладка:** `ultraembedded/usb_sniffer` — снять реальный трафик контроллера перед написанием или верификацией host core.
3. **Inference:** `hls4ml` или `FINN` — обучать на ПК, деплоить на FPGA. Не писать NPU с нуля без причины.
4. **Видео (опционально):** PS Eye через `pseyepy` / `PS3EYEDriver` на стороне хоста; для полностью на-FPGA тракта — `circuitvalley` как референс.

## Пробелы (ничего готового не существует)

| Гэп | Причина |
|---|---|
| Живая консоль (PS4/PS5) как USB-источник данных | Closed ecosystem; требует jailbreak / кастомных прошивок; feasibility низкая |
| Единый pipeline «DualShock + камера → FPGA → RL training» | Никто не собирался; собирается из кубиков выше |
| FPGA-ML под t27-тулчейн (не Xilinx Vivado/HLS) | hls4ml/FINN заточены под Xilinx; адаптация — наша работа |
| Resource-constrained FPGA + квантованные модели | BNN-PYNQ показывает направление, но не под t27 напрямую |
