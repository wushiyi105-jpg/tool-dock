from tool_dock.domain.catalog import Catalog, compile_contract
from tool_dock.ports.specs import SpecReader


class CatalogService:
    def __init__(self, reader: SpecReader) -> None:
        self.reader = reader

    def inspect(self, path: str) -> Catalog:
        return compile_contract(self.reader.read(path))
