"""
Root conftest — shared pytest configuration only.
DB fixtures live in tests/api/conftest.py and are NOT auto-used,
so parser/unit tests run without a database.
"""


# Configure asyncio mode globally
def pytest_configure(config):
    config.addinivalue_line("markers", "db: mark test as requiring a live database")
