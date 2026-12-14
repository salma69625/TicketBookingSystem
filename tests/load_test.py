
import asyncio
import httpx
import time
import statistics

URL = "http://127.0.0.1:8000/flights"

TOTAL_REQUESTS = 500
CONCURRENT_REQUESTS = 50

async def send_request(client, semaphore):
    async with semaphore:
        start = time.perf_counter()

        try:
            response = await client.get(URL)
            elapsed = time.perf_counter() - start

            return {
                "status": response.status_code,
                "time": elapsed
            }

        except httpx.RequestError:
            return {
                "status": "ERROR",
                "time": None
            }


async def main():
    semaphore = asyncio.Semaphore(CONCURRENT_REQUESTS)

    async with httpx.AsyncClient(timeout=30) as client:
        start = time.perf_counter()

        results = await asyncio.gather(
            *[
                send_request(client, semaphore)
                for _ in range(TOTAL_REQUESTS)
            ]
        )

        total_time = time.perf_counter() - start

    successful = [
        result for result in results
        if result["status"] == 200
    ]

    failed = TOTAL_REQUESTS - len(successful)

    response_times = [
        result["time"] for result in successful
    ]

    print("\n===== LOAD TEST RESULTS =====")
    print(f"Total Requests: {TOTAL_REQUESTS}")
    print(f"Concurrent Requests: {CONCURRENT_REQUESTS}")
    print(f"Successful Requests: {len(successful)}")
    print(f"Failed Requests: {failed}")
    print(f"Total Test Time: {total_time:.3f} seconds")

    if response_times:
        print(
            f"Average Response Time: "
            f"{statistics.mean(response_times):.4f} seconds"
        )
        print(f"Fastest Request: {min(response_times):.4f} seconds")
        print(f"Slowest Request: {max(response_times):.4f} seconds")
        print(
            f"Requests Per Second: "
            f"{len(successful) / total_time:.2f}"
        )


if __name__ == "__main__":
    asyncio.run(main())
