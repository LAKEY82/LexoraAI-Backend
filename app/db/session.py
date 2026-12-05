# Database session setup goes here (e.g. SQLAlchemy engine + SessionLocal).

from pymongo import AsyncMongoClient

from app.core.config import settings


# Create MongoDB client.
client = AsyncMongoClient(
    settings.MONGODB_URL
)

# Select database.
database = client[settings.DATABASE_NAME]


async def connect_to_database():
    """
    Verify that MongoDB is accessible.
    """

    await client.admin.command("ping")

    print("MongoDB connected successfully")


async def close_database():
    """
    Close MongoDB connection.
    """

    await client.close()


def get_database():
    """
    Return the database instance.
    """

    return database
