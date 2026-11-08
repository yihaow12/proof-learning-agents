import os

import uvicorn


def main():
    uvicorn.run("proof_learning.app:create_app", factory=True, host="127.0.0.1",
                port=int(os.getenv("PROOF_PORT", "8000")))


if __name__ == "__main__":
    main()
