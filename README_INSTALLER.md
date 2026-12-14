# BlitzMod Studio — Windows build

## Готовая установка
Установщик Windows x64 собирается автоматически в GitHub Actions:
- вручную через **Actions → Windows installer → Run workflow**;
- при push тега вида `v0.1.0`.

После завершения сборки скачайте артефакт **BlitzModStudio-Windows-x64** на странице запуска workflow. Внутри будет Inno Setup installer и portable-папка приложения.

Установщик ставит приложение в Program Files, добавляет пункт меню «Пуск», по выбору создаёт ярлык на рабочем столе и предлагает запустить программу после установки. Python на компьютере пользователя не требуется.

## Локальная сборка (Windows)

Из корневой папки репозитория, находящейся в родительской папке под именем `blitzmod`:

```powershell
python -m pip install -r blitzmod/requirements-gui.txt
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --windowed --onedir --name BlitzModStudio --paths . --collect-all PySide6 --collect-all pyqtgraph --collect-all OpenGL --collect-all numpy --collect-all lz4 --collect-all pygltflib blitzmod/launcher_gui.py
choco install innosetup --yes
& "$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe" /Qp blitzmod/installer/BlitzModStudio.iss
```

## Примечания

- Сборка предназначена для Windows x64.
- PyInstaller создаёт автономную папку приложения; Inno Setup упаковывает её в обычный установщик `.exe`.
- Сборка не подписана цифровым сертификатом. Windows SmartScreen может показать предупреждение о неизвестном издателе.
- Это установщик текущего раннего GUI-инкремента, а не подтверждение совместимости всех операций с игровыми ресурсами.