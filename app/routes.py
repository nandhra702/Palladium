"""
Flask routes — dashboard and cluster detail
"""
import json
from flask import Blueprint, render_template, abort

from app.models import (
    get_db,
    get_all_clusters,
    get_cluster_row,
    get_articles_for_cluster,
)

bp = Blueprint('main', __name__)


@bp.route('/')
def dashboard():
    conn     = get_db()
    clusters = get_all_clusters(conn)
    return render_template('dashboard.html', clusters=clusters)


@bp.route('/cluster/<int:cluster_id>')
def cluster_detail(cluster_id):
    conn    = get_db()
    cluster = get_cluster_row(conn, cluster_id)

    if not cluster:
        abort(404)

    articles = get_articles_for_cluster(conn, cluster_id)

    coverage = None
    if cluster['coverage_data']:
        try:
            coverage = json.loads(cluster['coverage_data'])
        except json.JSONDecodeError:
            coverage = None

    return render_template(
        'cluster.html',
        cluster=cluster,
        articles=articles,
        coverage=coverage,
    )
