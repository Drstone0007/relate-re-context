"""App entry point."""
from auth import login
from sync import upload

def run(user="alice"):
    session = login(user)
    result = upload(session)
    print("sync complete:", bool(result))
    return result

if __name__ == "__main__":
    run()
