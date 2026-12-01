# techservice

> mai db course autumn '26 cp

| № | Имя и фамилия |
|:---:|:---|
| 1 | Хан Альберт |
| 2 | Иванов Иван |
| 3 | Бурмакин Михаил |

---

## Запуск в Docker

Нужен Docker Compose. Если `.env` ещё нет:

```bash
cp .env.example .env
```

В `.env` задайте пароли; существующий файл не перезаписывайте. Затем:

```bash
docker compose up --build
```

`POSTGRES_USER` / `POSTGRES_PASSWORD` — админ.
`APP_DB_USER` / `APP_DB_PASSWORD` — приложение.

## Во время разработки

Код `app/` подключён через volume: сохранение Python-файла вызывает rerun
без пересборки контейнера.

## Документация

- [ER-диаграмма](docs/er.mmd)
- [Требования курсача](docs/cp_constraints.md)
- [Чек-лист функционала](docs/check_list.md)
