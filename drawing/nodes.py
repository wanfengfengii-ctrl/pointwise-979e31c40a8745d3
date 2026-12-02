from dataclasses import dataclass


def required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label}须为非空文字')
    return value


@dataclass(frozen=True, order=True)
class Node:
    id: str
    name: str

    def __post_init__(self):
        required_text(self.id, '接点号')
        required_text(self.name, '接点名称')


def index_nodes(nodes):
    indexed = {}
    for node in nodes:
        if node.id in indexed:
            raise ValueError(f'接点重号 {node.id}')
        indexed[node.id] = node
    return indexed
