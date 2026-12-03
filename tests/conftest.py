import pytest
from token_arena.schema import config
from token_arena.engine import Engine, create


@pytest.fixture
def cfg():
    return config("configs/experiment.json")


@pytest.fixture(scope="session")
def full(tmp_path_factory):
    s = create(
        tmp_path_factory.mktemp("arena") / "demo", config("configs/experiment.json")
    )
    Engine(s).run()
    return s
