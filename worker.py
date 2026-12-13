import time
import logging
from engine import run_cycle, SCAN_INTERVAL

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

def main():
    logging.info("MEME AI DESK WORKER STARTED")

    while True:
        started = time.monotonic()

        try:
            result = run_cycle()
            logging.info("Cycle: %s", result)

        except Exception as e:
            logging.error(
                "Worker error: %s",
                type(e).__name__
            )

        elapsed = time.monotonic() - started
        time.sleep(max(5, SCAN_INTERVAL - elapsed))

if __name__ == "__main__":
    main()
