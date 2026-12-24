# Liquid Slicer

Слайсер для фотополимерной печати на Ubuntu и Windows x64. Откройте CAD-модель или сетку, расставьте опоры и проверьте маски засветки перед печатью. Нарезку выполняет движок на Rust.

[Установка](#установка) · [Принтеры и форматы](#принтеры-и-форматы) · [Руководство](docs/guide.md)

![Стол Liquid Slicer с моделью на опорах и открытыми настройками опор](docs/liquid-slicer.png)

## Установка

**AppImage для Ubuntu 26.04+ (x86_64).** Скачайте `.AppImage` и `.AppImage.sha256` со страницы [релизов](https://github.com/intercontinentalmassacre/liquid-slicer-public/releases/latest). В каталоге с файлами выполните:

```sh
sha256sum -c Liquid-Slicer-*.AppImage.sha256
chmod +x Liquid-Slicer-*.AppImage
./Liquid-Slicer-*.AppImage
```

Python, модули импорта и движок входят в образ. Системные библиотеки интерфейса: `sudo apt install libgtk-4-1 libadwaita-1-0 libwebkitgtk-6.0-4`. Если FUSE недоступен, запустите `./Liquid-Slicer-*.AppImage --appimage-extract-and-run`. Чтобы вызвать движок без окна, добавьте `--engine --help`.

GitHub Actions проверяет изменения в `main` и pull request, собирает AppImage и тестирует его в Xvfb. При отправке тега `vX.Y.Z`, совпадающего с версией в `Cargo.toml`, после успешной проверки публикуются образ и SHA-256.

**Ubuntu.** Понадобятся Rust с Cargo, `curl`, `python3-venv`, `python3-gi`, `python3-cairo`, `gir1.2-gtk-4.0`, `gir1.2-adw-1` с libadwaita 1.7 или новее и `gir1.2-webkit-6.0`. Установщик соберёт движок, загрузит зависимости Python и добавит Liquid Slicer в меню приложений.

```sh
git clone https://github.com/intercontinentalmassacre/liquid-slicer-public.git
cd liquid-slicer-public
./install.sh
```

**Windows x64.** Нативный комплект собирается из исходников на Linux x86-64. [Зависимости и запуск Windows-сборки](docs/guide.md#версия-для-windows-x64)

```sh
python3 desktop/windows/build-native.py
```

## От модели до печати

1. **Подготовьте детали.** Импортируйте STL, OBJ, 3MF, STEP, IGES или Rhino 3DM. Расставьте модели на столе, добавьте полости, дренажные отверстия и опоры. Сохраните столы, настройки печати и ручную разметку в проект `.liquid`.
2. **Проверьте слои.** Просмотрите маски в разрешении принтера. Слайсер отмечает острова, слабо опёртые области, касания краёв и полости, которые могут работать как присоски. [Пример сравнения слоёв](docs/liquid-slicer-layer-difference.png)
3. **Сохраните задание.** Формат выбирается в профиле принтера. Для совместимых устройств доступна передача по сети. [Настройка передачи](docs/guide.md#передача-на-принтер)

На вкладке **Подготовка** откройте **Модели → Добавить примитив**, чтобы поставить на стол куб, цилиндр, сферу или конус.

## Принтеры и форматы

| Формат | Примеры принтеров |
| --- | --- |
| CTB v3 и v4 | Creality LD-002H, Elegoo Mars 2 Pro, UniFormation GKtwo |
| GOO | Elegoo Mars 4 Ultra, Mars 5, Saturn 4 |
| FDG | Voxelab Polaris 5.5, Proxima 6, Ceres 8.9 |
| Encrypted CTB v4 | Elegoo Mars 5 Ultra, Saturn 4 Ultra 12K, Phrozen Sonic Mini 8K |

Для Mars 4 Ultra, Mars 5 Ultra, Saturn 3, Saturn 3 Ultra и Saturn 4 Ultra 12K/16K по умолчанию используется GOO без ключа. Формат можно изменить в **Параметрах принтера**. Для Encrypted CTB v4 нажмите **Выбрать ключ CTB…** или задайте `LIQUID_SLICER_CTB_KEY_FILE`. [Настройка ключа](docs/guide.md#encrypted-ctb-v4) · [Каталог профилей](desktop/printers.json)

## Командная строка

После сборки движка командой `cargo build --locked --release` можно нарезать STL напрямую. В примере выбран профиль Elegoo Mars 5.

```sh
./target/release/liquid-slicer-engine slice \
  --printer elegoo-mars-5 --layer 0.05 --supports model.stl plate.goo
```

[Параметры CLI и тесты](docs/guide.md#командная-строка-и-проверка)

## Лицензия

[GNU AGPL v3](LICENSE) · [Сторонние компоненты и авторство](THIRD_PARTY.md)