from specimens.archive import SampleArchive
from specimens.issue import issue_sample
from specimens.print_view import render_print_view
from web.views import number, page, required


def submit_issue(db, fields):
    sample = issue_sample(db, required(fields, 'drawing'), number(fields, 'revision'),
                          number(fields, 'confirmation', optional=True), required(fields, 'source'))
    return page(f'试样 #{sample.number}', render_print_view(sample), 201)


def show_sample(db, fields):
    requested = number(fields, 'number')
    sample = SampleArchive(db).find(requested)
    if sample is None:
        raise LookupError(f'试样 #{requested} 不存在')
    return page(f'试样 #{sample.number}', render_print_view(sample))
