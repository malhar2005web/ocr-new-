import React, { useState, useEffect } from 'react';
import { Search, Filter, Eye, Download, RefreshCw, ChevronLeft, ChevronRight, FileJson, FileText, Car } from 'lucide-react';
import { api } from '../services/api';

export default function ExplorerView({ onSelectDocument, onSelectVehicle }) {
  const [records, setRecords] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);

  // Filters + Segregation
  const [category, setCategory] = useState('all'); // all, documents, vehicles
  const [filename, setFilename] = useState('');
  const [documentType, setDocumentType] = useState('');
  const [status, setStatus] = useState('');
  const [fromDate, setFromDate] = useState('');
  const [page, setPage] = useState(1);
  const [limit] = useState(15);

  const fetchRecords = async () => {
    setLoading(true);
    try {
      let docItems = [];
      let vehItems = [];
      let docTotal = 0;
      let vehTotal = 0;

      if (category === 'all' || category === 'documents') {
        const res = await api.listDocuments({
          filename: filename || undefined,
          documentType: documentType || undefined,
          status: status || undefined,
          fromDate: fromDate || undefined,
          page: category === 'documents' ? page : 1,
          limit,
          sortBy: 'created_at',
          sortOrder: 'DESC'
        });
        docTotal = res.total || 0;
        docItems = (res.documents || []).map(doc => ({
          uid: `doc-${doc.id}`,
          category: 'document',
          sr_no: doc.sr_no,
          id: doc.id,
          filename: doc.filename,
          type_label: (doc.document_type || 'unclassified').replace(/_/g, ' '),
          status: doc.status || 'completed',
          detail_col: `${doc.page_count || 1} ${doc.page_count === 1 ? 'Pg' : 'Pgs'}`,
          created_at: doc.created_at,
          download_url: api.getDownloadUrl(doc.id),
          raw_obj: doc,
        }));
      }

      if ((category === 'all' || category === 'vehicles') && !documentType) {
        const vRes = await api.listVehicles({
          page: category === 'vehicles' ? page : 1,
          limit,
        });
        vehTotal = vRes.total || 0;
        vehItems = (vRes.records || []).map(v => ({
          uid: `veh-${v.sr_no}`,
          category: 'vehicle',
          sr_no: v.sr_no,
          id: v.sr_no,
          filename: v.filename,
          type_label: v.data?.formatted_plate || v.data?.plate_number || 'No Plate',
          status: v.status === 'completed' ? 'completed' : 'review_needed',
          detail_col: `${v.total_plates || 0} ${v.total_plates === 1 ? 'Plate' : 'Plates'}`,
          created_at: v.created_at,
          download_url: api.getVehicleOriginalUrl(v.sr_no),
          raw_obj: v,
        }));

        if (filename) {
          const q = filename.toLowerCase().trim();
          const qNorm = q.replace(/[^a-z0-9]/g, '');
          vehItems = vehItems.filter(v =>
            (v.filename || '').toLowerCase().includes(q) ||
            (v.type_label || '').toLowerCase().replace(/[^a-z0-9]/g, '').includes(qNorm)
          );
        }
        if (status) {
          vehItems = vehItems.filter(v => v.status === status);
        }
      }

      const merged = [...docItems, ...vehItems].sort(
        (a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()
      );
      setRecords(category === 'all' ? merged.slice(0, limit) : merged);
      setTotal(category === 'documents' ? docTotal : category === 'vehicles' ? vehTotal : (docTotal + vehTotal));
    } catch (err) {
      console.error('Failed to load records:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRecords();
  }, [page, category, documentType, status]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    setPage(1);
    fetchRecords();
  };

  const handleExportJSON = (item) => {
    const dataToExport =
      item.category === 'vehicle'
        ? item.raw_obj
        : (item.raw_obj.polished_json || item.raw_obj.normalized_json || item.raw_obj);
    const dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(dataToExport, null, 2));
    const dlAnchor = document.createElement('a');
    dlAnchor.setAttribute('href', dataStr);
    dlAnchor.setAttribute('download', `${item.filename || 'record'}_extracted.json`);
    dlAnchor.click();
  };

  const totalPages = Math.ceil(total / limit) || 1;

  return (
    <div className="animate-fade-in">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', marginBottom: 20, flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 className="page-title">Document & Vehicle Explorer</h1>
          <p className="page-desc">Search, segregate, and inspect invoices, documents, and vehicle ANPR records.</p>
        </div>

        {/* Category Segregator Pills */}
        <div style={{ display: 'inline-flex', gap: 6, background: 'var(--bg-card)', padding: 5, borderRadius: 10, border: '1px solid var(--border-subtle)', boxShadow: 'var(--shadow-sm)' }}>
          {[
            { key: 'all', label: 'All Records' },
            { key: 'documents', label: 'Invoices / Documents' },
            { key: 'vehicles', label: 'Vehicle Images' },
          ].map(tab => (
            <button
              key={tab.key}
              onClick={() => { setCategory(tab.key); setPage(1); if (tab.key === 'vehicles') setDocumentType(''); }}
              style={{
                padding: '7px 14px',
                fontSize: '0.82rem',
                fontWeight: 600,
                borderRadius: 7,
                border: 'none',
                cursor: 'pointer',
                background: category === tab.key ? 'var(--tiffany-tint)' : 'transparent',
                color: category === tab.key ? 'var(--tiffany-deep)' : 'var(--text-muted)',
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Filter Toolbar */}
      <div className="card" style={{ marginBottom: 24, padding: '18px 24px' }}>
        <form onSubmit={handleSearchSubmit} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 14, alignItems: 'center' }}>
          {/* Filename or Plate Search */}
          <div style={{ position: 'relative' }}>
            <input 
              type="text" 
              className="form-input" 
              placeholder={category === 'vehicles' ? 'Search filename or plate...' : 'Search filename or plate...'}
              value={filename}
              onChange={(e) => setFilename(e.target.value)}
              style={{ paddingLeft: 34 }}
            />
            <Search size={16} color="var(--text-dim)" style={{ position: 'absolute', left: 10, top: 12 }} />
          </div>

          {/* Document Type Filter */}
          <select 
            className="form-select"
            value={documentType}
            disabled={category === 'vehicles'}
            onChange={(e) => { setDocumentType(e.target.value); setPage(1); }}
          >
            <option value="">All Document Types</option>
            <option value="tax_invoice">Tax Invoice</option>
            <option value="delivery_challan">Delivery Challan</option>
            <option value="purchase_order">Purchase Order</option>
            <option value="contract_agreement">Contract / Agreement</option>
            <option value="bank_statement">Bank Statement</option>
            <option value="salary_slip">Salary Slip</option>
            <option value="generic_document">Generic Document</option>
          </select>

          {/* Status Filter */}
          <select 
            className="form-select"
            value={status}
            onChange={(e) => { setStatus(e.target.value); setPage(1); }}
          >
            <option value="">All Statuses</option>
            <option value="completed">Completed / Valid</option>
            <option value="review_needed">Review Needed</option>
            <option value="processing">Processing</option>
            <option value="failed">Failed</option>
          </select>

          {/* Date Filter */}
          <div style={{ display: 'flex', gap: 8 }}>
            <input 
              type="date" 
              className="form-input" 
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              title="From Date"
            />
          </div>

          {/* Actions */}
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="submit" className="btn btn-primary" style={{ flex: 1 }}>
              <Filter size={15} /> Apply
            </button>
            <button 
              type="button" 
              className="btn btn-secondary"
              onClick={() => { setFilename(''); setDocumentType(''); setStatus(''); setFromDate(''); setPage(1); fetchRecords(); }}
            >
              <RefreshCw size={15} />
            </button>
          </div>
        </form>
      </div>

      {/* Results Table */}
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <div style={{ fontSize: '0.9rem', color: 'var(--text-muted)' }}>
            Showing {records.length} of {total} records
          </div>
        </div>

        {loading ? (
          <div style={{ textAlign: 'center', padding: '48px 0', color: 'var(--text-muted)' }}>
            Loading records...
          </div>
        ) : records.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '48px 0', color: 'var(--text-muted)' }}>
            No records matched your query. Try clearing filters.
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
                  <th>Date Ingested</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {records.map((item, idx) => (
                  <tr key={item.uid}>
                    <td style={{ fontWeight: 700, color: 'var(--primary)', fontFamily: 'var(--font-mono)' }}>
                      #{item.sr_no || ((page - 1) * limit + idx + 1)}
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
                    <td>{item.detail_col}</td>
                    <td style={{ color: 'var(--text-dim)', fontSize: '0.82rem' }}>
                      {item.created_at ? new Date(item.created_at).toLocaleString() : 'N/A'}
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: 8 }}>
                        <button 
                          className="btn btn-secondary" 
                          style={{ padding: '6px 10px', fontSize: '0.8rem' }}
                          title="Export JSON"
                          onClick={() => handleExportJSON(item)}
                        >
                          <FileJson size={14} />
                        </button>
                        <a 
                          href={item.download_url} 
                          className="btn btn-secondary" 
                          style={{ padding: '6px 10px', fontSize: '0.8rem' }}
                          title="Download Original File"
                          download
                        >
                          <Download size={14} />
                        </a>
                        <button 
                          className="btn btn-primary" 
                          style={{ padding: '6px 12px', fontSize: '0.8rem' }}
                          onClick={() =>
                            item.category === 'vehicle'
                              ? onSelectVehicle(item.sr_no)
                              : onSelectDocument(item.id)
                          }
                        >
                          <Eye size={14} /> Inspect
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Bar */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 20 }}>
          <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
            Page {page} of {totalPages}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button 
              className="btn btn-secondary" 
              disabled={page <= 1}
              onClick={() => setPage(p => Math.max(1, p - 1))}
              style={{ opacity: page <= 1 ? 0.5 : 1 }}
            >
              <ChevronLeft size={16} /> Prev
            </button>
            <button 
              className="btn btn-secondary" 
              disabled={page >= totalPages}
              onClick={() => setPage(p => p + 1)}
              style={{ opacity: page >= totalPages ? 0.5 : 1 }}
            >
              Next <ChevronRight size={16} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
