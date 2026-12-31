# Приёмка WhereIAm по ПР1–ПР8

Проверены 26 пунктов на Windows 11 (сборка 26300). Выполнено 25 автоматических тестов за 41,163 с, все прошли. Дополнительно проведены проверка в Chrome, запуск из распакованного архива и восстановление отдельного снимка. Номера пунктов совпадают с порядком строк на странице «Совместная работа».

## Условия и повторение проверки

- Изолированное окружение CPython 3.12.16, SQLite 3.55.0, [14 пакетов](flask_project/requirements.txt), включая Flask 3.1.3, SQLAlchemy 2.1.10 и Flask-Migrate 4.1.0. Приложение установлено через uv из локального кэша. Проверка зависимостей прошла.
- Пустой каталог данных, один локальный игрок. Из распакованной сборки `python run.py` вернул HTTP 200 на 127.0.0.1:8000. Созданы 30 локаций СФУ и 21 города. Команда `python -m flask --app whereiam db check` не обнаружила расхождений схемы.
- В [flask_project](flask_project) запустите `python -m unittest discover -v`. Для проверки интерфейса в отдельном окружении с теми же зависимостями и Playwright 1.66.1 выполните `python browser_check.py`. Требуются установленный Chrome и доступ в интернет.
- Проверены Chrome 159.0.8154.113 без окна, 390×844 и 1440×900, на одном компьютере. Испытания на переустановленной ОС, минимальном оборудовании и других браузерах не проводились.

## Результаты по требованиям

Все проверки в таблице прошли в описанной среде. Столбец «Проверка» ведёт к тесту или инструкции для воспроизведения.

| № | Требование | Результат | Код | Проверка |
| --- | --- | --- | --- | --- |
| 1 | **Старт и сброс сессии** · I1 · ПР1–3, 5, 7 | Новая игра начинается с нуля. Сброс сохраняет второй режим и записанные рекорды. | [routes.py](flask_project/whereiam/routes.py) | [test_game.py](flask_project/test_game.py) |
| 2 | **Подбор заданий** · I1 / F3 · ПР1–3, 7 | В пяти раундах нет повторения локации или фото. Нехватка заданий блокирует старт. | [catalog.py](flask_project/whereiam/catalog.py) | [test_game.py](flask_project/test_game.py) |
| 3 | **Экран раунда** · I2 / U1 · ПР1–5, 7–8 | Видны фото, карта, счёт и номер раунда. После ответа появляются обе точки, линия, расстояние и баллы. | [templates/round.html](flask_project/whereiam/templates/round.html) | [browser_check.py](flask_project/browser_check.py) |
| 4 | **Расстояние и баллы** · I2 / F4 · ПР2, 4–5 | На экваторе 1° даёт 111 194,927 м. Проверены пороги и убывание баллов для 0–30 000 м. | [modes.py](flask_project/whereiam/modes.py) | [test_game.py](flask_project/test_game.py) |
| 5 | **Одно начисление за раунд** · I2 / R2 · ПР2, 4–5, 7 | При двух одновременных запросах начисление одно. После отката ответ можно отправить снова. | [routes.py](flask_project/whereiam/routes.py) | [test_game.py](flask_project/test_game.py) |
| 6 | **Состояния сессии и раунда** · I1–I3 · ПР3–5, 7 | Переход без ответа запрещён. После последнего ответа игра завершается, при сбросе отменяется. | [models.py](flask_project/whereiam/models.py) | [test_game.py](flask_project/test_game.py) |
| 7 | **Сбой карты или недоступная локация** · R1–R2 · ПР2–4, 7 | Отказ тайлов или Leaflet допускает повтор с тем же фото и счётом. Нехватка заданий сохраняет итог. | [templates/round.html](flask_project/whereiam/templates/round.html) | [browser_check.py](flask_project/browser_check.py) |
| 8 | **Информационные страницы и интерфейс** · I5 / F5 / X1 · ПР1–3, 8 | Главная, правила, авторы, источники и возврат доступны на двух ширинах экрана. | [templates/authors.html](flask_project/whereiam/templates/authors.html) | [browser_check.py](flask_project/browser_check.py) |
| 9 | **Конфигурация режимов** · S1 · ПР1–2, 5 | Число раундов, контур, центр, масштаб и шкала заданы для каждого режима. | [modes.py](flask_project/whereiam/modes.py) | [test_game.py](flask_project/test_game.py) |
| 10 | **Гостевое сохранение** · I3 / F3 · ПР1–6 | Работают имя и анонимная запись. До завершения запись отклоняется. Выход без сохранения доступен. | [routes.py](flask_project/whereiam/routes.py) | [test_leaderboard.py](flask_project/test_leaderboard.py) |
| 11 | **Проверка имени и уникальности** · I3 · ПР2, 4–6 | Пустое имя отклоняется. Пробелы и регистр учтены. Конфликт не подменяет запись. | [leaderboard.py](flask_project/whereiam/leaderboard.py) | [test_leaderboard.py](flask_project/test_leaderboard.py) |
| 12 | **Атомарная запись и позиция** · I3 / R2 · ПР2, 4–6 | Повтор возвращает прежний рекорд. Место вычисляется после фиксации записи. | [leaderboard.py](flask_project/whereiam/leaderboard.py) | [test_leaderboard.py](flask_project/test_leaderboard.py) |
| 13 | **Просмотр рейтинга** · I4 · ПР1–3, 5–6 | Рейтинги разделены по режимам. При равных очках порядок определяют дата и ID. | [leaderboard.py](flask_project/whereiam/leaderboard.py) | [test_leaderboard.py](flask_project/test_leaderboard.py) |
| 14 | **Регистрация, вход и выход** · I6 / I7 · ПР1–3 | Регистрация открывает сеанс игрока. Проверены ошибки, вход, выход и ограничения роли. | [players.py](flask_project/whereiam/players.py) | [test_players.py](flask_project/test_players.py) |
| 15 | **Рекорды из профиля** · AU1 / I4 · ПР1–3 | Имя берётся из аккаунта. Сохраняется история игр, в рейтинге виден лучший результат профиля по режиму. | [leaderboard.py](flask_project/whereiam/leaderboard.py) | [test_players.py](flask_project/test_players.py) |
| 16 | **Граница модуля рейтинга** · ПР5–6, 8 | Методы save, rank и list отделены от маршрутов. Запись создаёт Record.create. | [leaderboard.py](flask_project/whereiam/leaderboard.py) | [test_leaderboard.py](flask_project/test_leaderboard.py) |
| 17 | **Административный доступ** · A1 / F1 · ПР1–3, 8 | Маршруты A1–A4 проверяют роль и срок сеанса. Пароль хранится в виде хеша. | [admin.py](flask_project/whereiam/admin.py) | [test_catalog.py](flask_project/test_catalog.py) |
| 18 | **Просмотр каталога** · A1 / F2 · ПР1–3, 5, 8 | Поиск по тексту и координатам сочетается с фильтром режима, сортировкой и просмотром фото. | [catalog.py](flask_project/whereiam/catalog.py) | [test_catalog.py](flask_project/test_catalog.py) |
| 19 | **Добавление локации** · A2 / F2 · ПР2–5, 7–8 | Работают JPEG и PNG, метка карты и ручной ввод. Публикация добавляет запись в каталог. | [templates/admin/edit.html](flask_project/whereiam/templates/admin/edit.html) | [browser_check.py](flask_project/browser_check.py) |
| 20 | **Проверка ввода и сбой публикации** · A2 / F2 · ПР2, 4–5, 7 | Проверены формат, размер, границы территории и откат при ошибке записи. | [catalog.py](flask_project/whereiam/catalog.py) | [test_catalog.py](flask_project/test_catalog.py) |
| 21 | **Изменение и исключение локации** · A3 / A4 · ПР1–3, 5, 7 | Редактирование и исключение меняют последующую выборку. Выданное фото и координаты сохраняются. | [models.py](flask_project/whereiam/models.py) | [test_catalog.py](flask_project/test_catalog.py) |
| 22 | **Компоненты и локальный запуск** · X2 / X3 · ПР2, 5, 8 | Сборка запускается с Flask, SQLAlchemy и SQLite. Файлы фотографий хранятся отдельно. | [__init__.py](flask_project/whereiam/__init__.py) | [test_migration.py](flask_project/test_migration.py) |
| 23 | **Связи компонентов** · ПР5, 7–8 | Проверены связи сессии, раунда, ответа и рекорда и выбор доступных локаций. | [models.py](flask_project/whereiam/models.py) | [test_migration.py](flask_project/test_migration.py) |
| 24 | **Миграции и восстановление** · R3 / S2 · ПР2, 8 | На отдельной копии восстановлены БД, фотографии и ключ. Проверен снимок настроек режимов. | [maintenance.py](flask_project/whereiam/maintenance.py) | [test_acceptance.py](flask_project/test_acceptance.py) |
| 25 | **Замеры локальной версии** · P1 / P2 / X2 · ПР2, 8 | Все локальные операции уложились в лимиты. Длительности сетевых запросов записаны отдельно. | [routes.py](flask_project/whereiam/routes.py) | [test_acceptance.py](flask_project/test_acceptance.py) |
| 26 | **Руководства и комплект поставки** · S3 / X1 · ПР1–2, 8 | Проверены распакованные исходники, установка зависимостей, миграции, стартовая БД и 51 фото. | [seed.py](flask_project/whereiam/seed.py) | [README.md](flask_project/README.md) |

## Сверка 16 диаграмм

ПР1 задаёт цель и роли. Для среды и реализации применены ПР2 и ПР8. Имена операций в Python записаны в snake_case. Стрелки интерфейсов реализованы вызовами методов и HTTP-запросами. Состояния раунда определяются по выданному заданию и наличию ответа.

| Работа и рисунок | Соответствие коду и проверкам |
| --- | --- |
| ПР3, 1 и 5 | Главная, игра, рейтинг и справка доступны гостю. Маршруты профиля и администратора разделены. Пункты 1–3, 8, 10, 13–21. |
| ПР3, 2 | Выбор фото → метка → подтверждение → оценка → показ результата. Пункты 2–7. |
| ПР3, 3 | Сохранение рекорда и публикация локации проходят проверку до записи. Пункты 10–12 и 19–20. |
| ПР3, 4 | Регистрация, вход и личный рекорд. Пункты 14–15. |
| ПР4, 1 | I2 допускает повтор загрузки карты. Повтор ответа возвращает прежний результат. Пункты 3–7. |
| ПР4, 2 | I3 допускает отказ, другое имя при конфликте, анонимную запись или вход. Пункты 10–12 и 15. |
| ПР4, 3 | A2 проверяет права, фото и точку. Ошибки позволяют исправить форму. Пункты 17–20. |
| ПР5, 1 | В modes.py находятся GameMode, Area, GeoPoint, ScoreScale и перечисления. В models.py находятся GameSession, Round, RoundResult, Location, PhotoAsset и Record. LocationData, LocationCatalog и Leaderboard отвечают за операции с каталогом и рейтингом. Пункты 4, 6, 9, 16, 19, 23. |
| ПР6, 1 и 2 | routes.submit_round → Leaderboard.save → Record.create → commit → Leaderboard.rank → ответ с местом → по желанию I4 и Leaderboard.list. Пункты 10–16. |
| ПР7, 1 | GameSession.start → ACTIVE → next_round и confirm_round → finish_round → COMPLETED. Сброс и нехватка заданий ведут в CANCELLED. Пункты 1, 5–7. |
| ПР7, 2 | Выданный Round фиксирует цель и фото. Метку можно менять до evaluate. Один RoundResult означает confirmed. Далее разрешён переход. Пункты 3–6. |
| ПР7, 3 | Location.create и update публикуют данные. deactivate исключает локацию из available, история остаётся. Пункты 18–21. |
| ПР8, 1 | IWeb соответствует маршрутам и шаблонам. IGameSession, ILocations и ILeaderboard реализуют GameSession, LocationCatalog и Leaderboard. ILocationStorage и IRecordStorage используют модели, storage.py и photos.py. ITiles связывает Leaflet с OpenStreetMap. Пункты 16, 22–23. |
| ПР8, 2 | Браузер обращается к локальному Flask по HTTP, к тайлам, библиотеке и шрифтам по HTTPS. Сервер работает с SQLite и каталогом media. Пункты 22–26. |

## Время выполнения

В [test_acceptance.py](flask_project/test_acceptance.py) один клиент Flask последовательно проходит две игры. Замеры сделаны через perf_counter без сети и рендеринга. Сценарий до проверки резервной копии занял 5,544 с. Указаны максимумы одного прогона.

| Операция | Число запросов или переходов | Максимум, с | Лимит, с |
| --- | ---: | ---: | ---: |
| Публичная страница | 5 | 0,0529 | 2 |
| Старт с переходом на первый раунд | 2 | 0,7287 | 2 |
| Подтверждение и расчёт | 10 | 0,0257 | 1 |
| Следующий раунд с получением страницы | 8 | 0,0607 | 3 |
| Запись и определение места | 2 | 0,0234 | 2 |
| Добавление PNG ровно 5 МиБ с публикацией | 1 | 0,0648 | 15 |
| Сохранение правки локации | 1 | 0,0071 | 3 |

PNG размером 5 МиБ + 1 байт отклонён. Браузерный сценарий занял 23,744 с. От нажатия «Далее» до видимости следующей фотографии прошло 0,177–0,338 с за восемь переходов. Максимумы отдельных запросов в Chrome по request.timing, в миллисекундах, без суммирования параллельных загрузок

| Режим | Тайлы OSM | Leaflet с unpkg | CSS Google Fonts | Файлы шрифта |
| --- | ---: | ---: | ---: | ---: |
| СФУ | 849 | 783 | 542 | 624 |
| Красноярск | 1 186 | 832 | 513 | 350 |

## Сохранность данных

На копии существующей базы проверены обновление с 3ab72c8df511 до 8a01c7a2ef11, повторный запуск и восстановление из автоматической копии. Совпали данные 51 локации, 51 фото, пяти результатов раундов и одного рекорда. Все 51 файла открылись по исходным ссылкам. Сверены содержимое media, session.key и снимок modes.py. SQLite integrity_check вернул ok, foreign_key_check не нашёл нарушений. Исходные данные остались без изменений.

В автоматическом сценарии отдельно проверена ручная копия с 52 локациями и двумя рекордами после загрузки предельного фото. Порядок восстановления приведён в [руководстве](flask_project/README.md).
