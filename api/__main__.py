import uvicorn


def main() -> None:
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000)  # no login, so this computer only


if __name__ == "__main__":
    main()
