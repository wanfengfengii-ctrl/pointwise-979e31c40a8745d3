from dataclasses import dataclass
from html import escape
from urllib.parse import urlencode

from drawing.nodes import required_text


@dataclass(frozen=True)
class Page:
    status: int
    body: str


def text(value):
    return escape(str(value), quote=True)


def url(path, **fields):
    return f'{path}?{urlencode(fields)}' if fields else path


def link(label, path, **fields):
    return f'<a href="{text(url(path, **fields))}">{text(label)}</a>'


def hidden(name, value):
    return f'<input type="hidden" name="{text(name)}" value="{text(value)}">'


def input_field(name, label, value=''):
    return f'<label>{text(label)} <input name="{text(name)}" value="{text(value)}" required></label>'


def select_field(name, label, options):
    choices = ''.join(f'<option value="{text(value)}">{text(caption)}</option>' for value, caption in options)
    return f'<label>{text(label)} <select name="{text(name)}" required>{choices}</select></label>'


def form(action, content, method='post'):
    return f'<form action="{text(action)}" method="{text(method)}" accept-charset="UTF-8">{content}</form>'


def required(fields, name):
    return required_text(fields.get(name), f'字段 {name}')


def number(fields, name, *, optional=False):
    raw = fields.get(name)
    if optional and (raw is None or raw == ''):
        return None
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal():
        raise ValueError(f'字段 {name} 须为正整数')
    result = int(raw)
    if result < 1 or result > 2**63 - 1:
        raise ValueError(f'字段 {name} 的编号超出范围')
    return result


def page(title, content, status=200):
    return Page(status, f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{text(title)} · 榆桥触读展图</title>
<style>
body {{ margin: 0; background: #f5f3eb; color: #23352c; font: 1rem/1.65 system-ui, sans-serif; }}
main {{ max-width: 55rem; margin: 2rem auto; padding: 0 1.25rem; }}
nav {{ background: #dfe9df; padding: .7rem max(1.25rem, calc((100% - 55rem)/2)); }}
a {{ color: #18523f; }} h1, h2, h3 {{ line-height: 1.25; }}
section, form, article {{ margin: 1rem 0; }}
form {{ padding: .85rem 1rem; background: #fffefa; border: 1px solid #b8c4b5; border-radius: .35rem; }}
label {{ display: block; margin: .4rem 0; }}
input, select, textarea, button {{ font: inherit; max-width: 100%; }}
textarea {{ display: block; width: 100%; min-height: 7rem; box-sizing: border-box; }}
button {{ margin: .4rem .4rem 0 0; padding: .25rem .65rem; }}
fieldset {{ border: 1px solid #b8c4b5; }}
@media print {{ nav, form, .screen-only {{ display: none; }} body {{ background: white; color: black; }} }}
</style></head><body><nav><a href="/">榆桥触读展图工作台</a></nav>
<main><h1>{text(title)}</h1>{content}</main></body></html>''')
