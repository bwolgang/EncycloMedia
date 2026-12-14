"""Circulation: lending items out, returns, and the Loans page."""
from __future__ import annotations

from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .common import catalog

bp = Blueprint("loans", __name__)


@bp.post("/item/<int:item_id>/lend")
def lend(item_id):
    cat = catalog()
    item = cat.get(item_id) or abort(404)
    f = request.form
    try:
        cat.lend(item_id, f.get("borrower"), f.get("loaned_on"), f.get("due_on"), f.get("notes"))
        flash(f"Lent “{item['title']}” to {' '.join(f.get('borrower', '').split())}.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return redirect(url_for("items.item", item_id=item_id) + "#circulation")


@bp.post("/item/<int:item_id>/return")
def return_item(item_id):
    cat = catalog()
    item = cat.get(item_id) or abort(404)
    try:
        loan = cat.return_item(item_id, request.form.get("returned_on"))
        flash(f"“{item['title']}” is back from {loan['borrower']} after {loan['days']} "
              f"day{'s' if loan['days'] != 1 else ''}.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    back = request.form.get("next")
    return redirect(back if back == url_for("loans.loans_page") else url_for("items.item", item_id=item_id) + "#circulation")


@bp.post("/loan/<int:loan_id>/delete")
def delete_loan(loan_id):
    item_id = catalog().delete_loan(loan_id)
    if item_id is None:
        abort(404)
    flash("Loan record deleted.", "ok")
    return redirect(url_for("items.item", item_id=item_id) + "#circulation")


@bp.get("/loans")
def loans_page():
    cat = catalog()
    return render_template("loans.html", out=cat.loans_out(), returned=cat.recent_returns(15),
                           today=date.today().isoformat())
