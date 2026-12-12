import argparse
import asyncio
import random
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database.session import database_manager
from app.models import Category, MarketPrice, Product

BATCH_SIZE = 10_000
CATEGORY_NAMES = ("Fiction", "Sci-Fi", "Non-Fiction")


async def seed_data(
    products_count: int,
    history_days: int,
    total_rows: int,
    seed: int,
) -> None:
    rng = random.Random(seed)
    now = datetime.now(UTC).replace(tzinfo=None)
    start_date = now - timedelta(days=history_days)
    history_seconds = history_days * 24 * 60 * 60

    try:
        async with database_manager.session() as session:
            categories = [
                Category(name=name, slug=name.lower().replace(" ", "-"))
                for name in CATEGORY_NAMES
            ]
            session.add_all(categories)
            await session.flush()

            products = [
                Product(
                    upc=f"DEMO-{seed}-{index:06d}",
                    title=f"Demo Book {index:06d}",
                    category_id=categories[index % len(categories)].id,
                    description=f"Demo book {index:06d}",
                    rating=rng.randint(1, 5),
                )
                for index in range(1, products_count + 1)
            ]
            session.add_all(products)
            await session.flush()

            product_ids = [product.id for product in products]
            for batch_start in range(0, total_rows, BATCH_SIZE):
                batch_size = min(BATCH_SIZE, total_rows - batch_start)
                price_rows: list[MarketPrice] = []
                for _ in range(batch_size):
                    price_excl_tax = Decimal(f"{rng.uniform(10.0, 500.0):.2f}")
                    tax = (price_excl_tax * Decimal("0.2")).quantize(Decimal("0.01"))
                    price_rows.append(
                        MarketPrice(
                            product_id=rng.choice(product_ids),
                            price_incl_tax=price_excl_tax + tax,
                            price_excl_tax=price_excl_tax,
                            tax=tax,
                            in_stock=rng.randint(0, 50),
                            scraped_at=start_date
                            + timedelta(seconds=rng.randrange(history_seconds)),
                        )
                    )
                session.add_all(price_rows)
                await session.commit()
    finally:
        await database_manager.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate demo data for performance benchmarks."
    )
    parser.add_argument("--products", type=int, default=1000)
    parser.add_argument("--history-days", type=int, default=90)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    asyncio.run(
        seed_data(
            products_count=args.products,
            history_days=args.history_days,
            total_rows=args.rows,
            seed=args.seed,
        ),
        loop_factory=asyncio.SelectorEventLoop,
    )


if __name__ == "__main__":
    main()
