import React, { useState, useEffect } from 'react';
import { FileText, CheckCircle2, AlertTriangle, XCircle, ArrowUpRight, RefreshCw, Car } from 'lucide-react';
import { api } from '../services/api';

export default function DashboardView({ onNavigate, onSelectDocument, onSelectVehicle }) {
  const [metrics, setMetrics] = useState({ total: 0, completed: 0, review: 0, failed: 0, docsCount: 0, vehiclesCount: 0 });
  const [recentItems, setRecentItems] = useState([]);
  const [categoryFilter, setCategoryFilter] = useState('all'); // all, document, vehicle
  const [loading, setLoading] = useState(true);

  const loadData = async () => {
    setLoading(true);
    try {
      const [docRes, vehRes] = await Promise.all([
        api.listDocuments({ limit: 8, sortBy: 'created_at', sortOrder: 'DESC' }).catch(() => ({ documents: [], total: 0 })),
        api.listVehicles({ limit: 8, page: 1 }).catch(() => ({ records: [], total: 0 })),
      ]);

      const docs = (docRes.documents || []).map(d => ({
        uid: `doc-${d.id}`,
        category: 'document',
        sr_no: d.sr_no,
        id: d.id,
        filename: d.filename,
        type_label: (d.document_type || 'unclassified').replace(/_/g, ' '),
        status: d.status || 'completed',
        count_label: `${d.page_count || 1} ${d.page_count === 1 ? 'Pg' : 'Pgs'}`,
        meta_label: `${((d.file_size || 0) / 1024).toFixed(1)} KB`,
        created_at: d.created_at,
      }));

      const vehicles = (vehRes.records || []).map(v => ({
        uid: `veh-${v.sr_no}`,
        category: 'vehicle',
        sr_no: v.sr_no,
        id: v.sr_no,
        filename: v.filename,
        type_label: v.data?.formatted_plate || v.data?.plate_number || 'No Plate',
        status: v.status === 'completed' ? 'completed' : 'review_needed',
        count_label: `${v.total_plates || 0} ${v.total_plates === 1 ? 'Plate' : 'Plates'}`,
        meta_label: `${v.processing_ms || 0} ms`,
        created_at: v.created_at,
      }));

      const combined = [...docs, ...vehicles].sort(
        (a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()
      );
      setRecentItems(combined);

      const docsTotal = docRes.total || docs.length;
      const vehiclesTotal = vehRes.total || vehicles.length;
      const total = docsTotal + vehiclesTotal;

      const completed =
        docs.filter(d => d.status === 'completed' || d.status === 'valid').length +
        vehicles.filter(v => v.status === 'completed').length;
      const review =
        docs.filter(d => d.status === 'review_needed' || d.status === 'calculation_mismatch').length +
        vehicles.filter(v => v.status !== 'completed').length;
      const failed = docs.filter(d => d.status === 'failed').length;

      setMetrics({ total, completed, review, failed, docsCount: docsTotal, vehiclesCount: vehiclesTotal });
    } catch (err) {
      console.error('Failed to load dashboard data:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const visibleItems = recentItems.filter(item =>
    categoryFilter === 'all' ? true : item.category === categoryFilter
  ).slice(0, 10);

  return (
    <div className="animate-fade-in">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 28, flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 className="page-title">Executive Dashboard</h1>
          <p className="page-desc">Overview of ingested invoices, documents, and vehicle ANPR records.</p>
        </div>
        <div style={{ display: 'flex', gap: 12 }}>
          <button className="btn btn-secondary" onClick={loadData}>
            <RefreshCw size={16} /> Refresh
          </button>
          <button className="btn btn-secondary" onClick={() => onNavigate('vehicle-upload')}>
            <Car size={16} /> Vehicle Image
          </button>
          <button className="btn btn-primary" onClick={() => onNavigate('upload')}>
            <FileText size={16} /> Extract Document
          </button>
        </div>
      </div>

      {/* Metrics Row */}
      <div className="metrics-grid">
        <div className="card metric-card">
          <div className="metric-icon-wrap" style={{ background: 'var(--tiffany-tint)', color: 'var(--tiffany-deep)' }}>
            <FileText size={28} />
          </div>
          <div>
            <div className="metric-val">{metrics.total}</div>
            <div className="metric-label">Total ({metrics.docsCount} Docs • {metrics.vehiclesCount} Vehicles)</div>
          </div>
        </div>

        <div className="card metric-card">
          <div className="metric-icon-wrap" style={{ background: 'rgba(16, 185, 129, 0.15)', color: '#10b981' }}>
            <CheckCircle2 size={28} />
          </div>
          <div>
            <div className="metric-val">{metrics.completed}</div>
            <div className="metric-label">Extracted & Verified</div>
          </div>
        </div>

        <div className="card metric-card">
          <div className="metric-icon-wrap" style={{ background: 'rgba(245, 158, 11, 0.15)', color: '#f59e0b' }}>
            <AlertTriangle size={28} />
          </div>
          <div>
            <div className="metric-val">{metrics.review}</div>
            <div className="metric-label">Awaiting User Review</div>
          </div>
        </div>

        <div className="card metric-card">
          <div className="metric-icon-wrap" style={{ background: 'rgba(239, 68, 68, 0.15)', color: '#ef4444' }}>
            <XCircle size={28} />
          </div>
          <div>
            <div className="metric-val">{metrics.failed}</div>
            <div className="metric-label">Processing Errors</div>
          </div>
        </div>
      </div>

      {/* Recent Activity Section */}
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20, flexWrap: 'wrap', gap: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
            <h2 style={{ fontSize: '1.2rem', fontWeight: 600 }}>Recently Processed Records</h2>
            <div style={{ display: 'inline-flex', gap: 6, background: 'var(--bg-subtle)', padding: 4, borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
              {[
                { key: 'all', label: 'All' },
                { key: 'document', label: 'Invoices / Docs' },
                { key: 'vehicle', label: 'Vehicle Images' },
              ].map(tab => (
                <button
                  key={tab.key}
                  onClick={() => setCategoryFilter(tab.key)}
                  style={{
                    padding: '4px 10px',
                    fontSize: '0.78rem',
                    fontWeight: 600,
                    borderRadius: 6,
                    border: 'none',
                    cursor: 'pointer',
                    background: categoryFilter === tab.key ? 'var(--bg-card)' : 'transparent',
                    color: categoryFilter === tab.key ? 'var(--tiffany-deep)' : 'var(--text-muted)',
                    boxShadow: categoryFilter === tab.key ? 'var(--shadow-sm)' : 'none',
                  }}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
          <button
            className="btn btn-secondary"
            style={{ fontSize: '0.82rem', padding: '6px 12px' }}
            onClick={() => onNavigate('explorer')}
          >
            View All Records <ArrowUpRight size={14} />
          </button>
        </div>

        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--text-muted)' }}>
            Loading document & vehicle feed...
          </div>
        ) : visibleItems.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '48px 0' }}>
            <FileText size={48} color="var(--text-dim)" style={{ marginBottom: 12 }} />
            <div style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-muted)' }}>No records found</div>
            <p style={{ fontSize: '0.88rem', color: 'var(--text-dim)', marginTop: 4, marginBottom: 16 }}>
              Upload an invoice, document, or vehicle image to see extraction results.
            </p>
            <div style={{ display: 'inline-flex', gap: 10 }}>
              <button className="btn btn-primary" onClick={() => onNavigate('upload')}>
                Upload Document
              </button>
              <button className="btn btn-secondary" onClick={() => onNavigate('vehicle-upload')}>
                Upload Vehicle Image
              </button>
            </div>
          </div>
        ) : (
          <div className="table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: 85 }}>SR NO</th>
                  <th>Filename</th>
                  <th>Category</th>
                  <th>Type / Plate No</th>
                  <th>Status</th>
                  <th>Items</th>
                  <th>Info</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {visibleItems.map((item, idx) => (
                  <tr key={item.uid}>
                    <td style={{ fontWeight: 700, color: 'var(--primary)', fontFamily: 'var(--font-mono)' }}>
                      #{item.sr_no || (idx + 1)}
                    </td>
                    <td style={{ fontWeight: 600 }}>{item.filename}</td>
                    <td>
                      {item.category === 'vehicle' ? (
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '3px 9px', borderRadius: 20, fontSize: '0.75rem', fontWeight: 600, background: 'rgba(99, 102, 241, 0.14)', color: 'var(--primary)' }}>
                          <Car size={12} /> Vehicle Image
                        </span>
                      ) : (
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '3px 9px', borderRadius: 20, fontSize: '0.75rem', fontWeight: 600, background: 'var(--tiffany-tint)', color: 'var(--tiffany-deep)' }}>
                          <FileText size={12} /> Invoice / Doc
                        </span>
                      )}
                    </td>
                    <td>
                      {item.category === 'vehicle' ? (
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--text-main)' }}>
                          {item.type_label}
                        </span>
                      ) : (
                        <span style={{ textTransform: 'capitalize', color: 'var(--text-muted)' }}>
                          {item.type_label}
                        </span>
                      )}
                    </td>
                    <td>
                      <span className={`badge badge-${item.status}`}>
                        {item.status.replace(/_/g, ' ')}
                      </span>
                    </td>
                    <td>{item.count_label}</td>
                    <td style={{ color: 'var(--text-muted)' }}>{item.meta_label}</td>
                    <td>
                      <button
                        className="btn btn-secondary"
                        style={{ padding: '6px 12px', fontSize: '0.8rem' }}
                        onClick={() =>
                          item.category === 'vehicle'
                            ? onSelectVehicle(item.sr_no)
                            : onSelectDocument(item.id)
                        }
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
