# Где я? · WhereIAm

Локальная игра по фотографиям Красноярска и кампуса СФУ. За пять раундов можно набрать до 25 000 очков. Игра доступна гостю и зарегистрированному игроку. Для работы с фотографиями есть отдельная панель администратора.

## Первый запуск в Windows

Установите Python 3.12. Если получили ZIP, распакуйте его целиком. В PowerShell из каталога с этим файлом выполните

~~~powershell
Set-Location .\flask_project
py -3.12 -m venv "$env:LOCALAPPDATA\WhereIAm\venv"
$python = "$env:LOCALAPPDATA\WhereIAm\venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
.\start.cmd
~~~

Откройте [игру](http://127.0.0.1:8000/). Остановка по Ctrl+C. Для повторного запуска достаточно `flask_project\start.cmd`. Сервер рассчитан на одного пользователя за этим компьютером. Для карты требуется интернет.

- [Правила, создание администратора, настройки, резервные копии и восстановление](flask_project/README.md)
- [26 проверок ПР1–ПР8, сопоставление диаграмм и замеры](ACCEPTANCE.md)
- [Версии зависимостей](flask_project/requirements.txt) и [стартовая коллекция](flask_project/seed)

Flask обслуживает HTML, CSS и JavaScript на 127.0.0.1. SQLAlchemy работает с локальной SQLite, Flask-Migrate обновляет схему. Рабочие данные и ключ сеанса хранятся отдельно от исходников в `%LOCALAPPDATA%\WhereIAm\data`. В поставке нет паролей или готовых аккаунтов.
