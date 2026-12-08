import React, { useState, useEffect } from 'react';
import { ArrowLeft, Car, Code, Copy, Check, Download, ShieldCheck, ZoomIn, FileText } from 'lucide-react';
import { api } from '../services/api';
import { copyTextToClipboard } from '../services/clipboard';

export default function VehicleDetailView({ srNo, onBack }) {
  const [record, setRecord] = useState(null);
  const [structuredData, setStructuredData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState('structured'); // structured, result, json
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const fetchVehicle = async () => {
      setLoading(true);
      try {
        const [res, structRes] = await Promise.all([
          api.getVehicle(srNo),
          api.getVehicleStructured(srNo).catch(() => null),
        ]);
        setRecord(res);
        setStructuredData(structRes);
      } catch (err) {
        console.error('Failed to load vehicle record:', err);
      } finally {
        setLoading(false);
      }
    };
    fetchVehicle();
  }, [srNo]);

  const structuredPayload = structuredData || {
    plate_number: record?.data?.plate_number || '',
    formatted_plate: record?.data?.formatted_plate || '',
    cropped_image_base64: '',
  };

  const handleCopyJSON = async () => {
    if (!record) return;
    const payload = activeTab === 'structured' ? structuredPayload : record;
    const ok = await copyTextToClipboard(JSON.stringify(payload, null, 2));
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleDownloadJSON = () => {
    if (!record) return;
    const payload = activeTab === 'structured' ? structuredPayload : record;
    const suffix = activeTab === 'structured' ? '_structured' : '_anpr';
    const dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(payload, null, 2));
    const dlAnchor = document.createElement('a');
    dlAnchor.setAttribute('href', dataStr);
    dlAnchor.setAttribute('download', `vehicle_sr_${srNo}_${record.data?.plate_number || 'anpr'}${suffix}.json`);
    dlAnchor.click();
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0', color: 'var(--text-muted)' }}>
        Loading vehicle number plate intelligence...
      </div>
    );
  }

  if (!record) {
    return (
      <div style={{ textAlign: 'center', padding: '80px 0' }}>
        <h2>Vehicle ANPR record not found.</h2>
        <button className="btn btn-primary" onClick={onBack} style={{ marginTop: 16 }}>
          <ArrowLeft size={16} /> Back to Explorer
        </button>
      </div>
    );
  }

  const originalUrl = api.getVehicleOriginalUrl(srNo);
  const primary = record.data;
  const badgeClass = record.status === 'completed' ? 'completed' : 'review_needed';

  return (
    <div className="animate-fade-in">
      {/* Top Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
        <button className="btn btn-secondary" onClick={onBack}>
          <ArrowLeft size={16} /> Back
        </button>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span className={`badge badge-${badgeClass}`}>
            {(record.status || 'completed').replace(/_/g, ' ')}
          </span>
          <button className="btn btn-secondary" onClick={handleDownloadJSON}>
            <Download size={15} /> Download JSON
          </button>
          <a href={originalUrl} className="btn btn-primary" download={record.filename || `vehicle_${srNo}.jpg`}>
            <Download size={15} /> Download Original
          </a>
        </div>
      </div>

      {/* Split View */}
      <div className="detail-split-view">
        {/* Left: Original Vehicle Photo */}
        <div className="card" style={{ display: 'flex', flexDirection: 'column', height: '100%', padding: 0, overflow: 'hidden' }}>
          <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--border-subtle)', background: 'rgba(15, 23, 42, 0.04)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div style={{ fontWeight: 600, fontSize: '0.9rem', display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ padding: '2px 8px', borderRadius: 4, background: 'var(--tiffany-tint)', color: 'var(--tiffany-deep)', fontWeight: 700, fontSize: '0.78rem', fontFamily: 'var(--font-mono)' }}>
                SR #{record.sr_no}
              </span>
              <Car size={16} color="var(--primary)" />
              {record.filename}
            </div>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-dim)' }}>
              {record.total_plates} {record.total_plates === 1 ? 'Plate' : 'Plates'} • {record.processing_ms} ms
            </div>
          </div>

          <div style={{ flex: 1, background: 'var(--bg-subtle)', display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 560, padding: 16 }}>
            <img
              src={originalUrl}
              alt="Uploaded Vehicle"
              style={{ maxWidth: '100%', maxHeight: 620, objectFit: 'contain', borderRadius: 8 }}
            />
          </div>
        </div>

        {/* Right: Plate Recognition Details & JSON */}
        <div className="card" style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
          <div className="tab-list">
            <button
              className={`tab-btn ${activeTab === 'structured' ? 'active' : ''}`}
              onClick={() => setActiveTab('structured')}
            >
              <FileText size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} /> Structured JSON
            </button>
            <button
              className={`tab-btn ${activeTab === 'result' ? 'active' : ''}`}
              onClick={() => setActiveTab('result')}
            >
              <Car size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} /> Plate Result
            </button>
            <button
              className={`tab-btn ${activeTab === 'json' ? 'active' : ''}`}
              onClick={() => setActiveTab('json')}
            >
              <Code size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} /> Vehicle JSON
            </button>
          </div>

          {activeTab === 'structured' && (
            <div style={{ display: 'flex', flexDirection: 'column', flex: 1 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <span style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                  Clean Vehicle Registration JSON (<code>/api/v1/vehicles/{srNo}/structured</code>)
                </span>
                <button className="btn btn-secondary" style={{ padding: '6px 12px', fontSize: '0.8rem' }} onClick={handleCopyJSON}>
                  {copied ? <Check size={14} color="var(--success)" /> : <Copy size={14} />} {copied ? 'Copied' : 'Copy JSON'}
                </button>
              </div>
              <div className="code-block" style={{ flex: 1, maxHeight: 560, overflowY: 'auto' }}>
                {JSON.stringify(structuredPayload, null, 2)}
              </div>
            </div>
          )}

          {activeTab === 'result' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              {!primary ? (
                <div style={{ padding: 32, textAlign: 'center', background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', color: 'var(--text-muted)' }}>
                  No license plate was detected in this image (`YOLO26n-OBB`, conf threshold 0.20).
                </div>
              ) : (
                <>
                  {/* Highlighted License Plate Card */}
                  <div style={{ padding: 20, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-subtle)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                    <div>
                      <div style={{ fontSize: '0.76rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--text-dim)', fontWeight: 600, marginBottom: 4 }}>
                        Recognized Registration Number
                      </div>
                      <div style={{ fontFamily: 'var(--font-mono)', fontSize: '1.8rem', fontWeight: 800, color: 'var(--text-main)', letterSpacing: '0.06em' }}>
                        {primary.formatted_plate || primary.plate_number || 'UNREADABLE'}
                      </div>
                    </div>
                    <div style={{ textAlign: 'right' }}>
                      <span className={`badge badge-${primary.verification_status === 'format_valid' ? 'completed' : 'review_needed'}`}>
                        <ShieldCheck size={14} /> {primary.verification_status?.replace('_', ' ')}
                      </span>
                      <div style={{ fontSize: '0.78rem', color: 'var(--text-dim)', marginTop: 6 }}>
                        Combined Score: <strong>{(primary.confidence * 100).toFixed(1)}%</strong>
                      </div>
                    </div>
                  </div>

                  {/* Cropped & Preprocessed Plate Previews */}
                  <div>
                    <div style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}>
                      <ZoomIn size={15} color="var(--primary)" /> Extracted & Enhanced Plate Crop (YOLO26n-OBB → OpenCV Crisp Zoom)
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                      <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-subtle)', textAlign: 'center' }}>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-dim)', marginBottom: 8, fontWeight: 600 }}>Preprocessed (OCR Input)</div>
                        <img
                          src={api.getVehicleCropUrl(srNo, 0, 'preprocessed')}
                          alt="Preprocessed Crop"
                          style={{ maxWidth: '100%', maxHeight: 110, objectFit: 'contain', borderRadius: 4 }}
                        />
                      </div>
                      <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-subtle)', textAlign: 'center' }}>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-dim)', marginBottom: 8, fontWeight: 600 }}>Raw OBB Crop</div>
                        <img
                          src={api.getVehicleCropUrl(srNo, 0, 'raw_crop')}
                          alt="Raw Crop"
                          style={{ maxWidth: '100%', maxHeight: 110, objectFit: 'contain', borderRadius: 4 }}
                        />
                      </div>
                    </div>
                  </div>

                  {/* Technical & OCR Audit Grid */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 12 }}>
                    <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)' }}>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-dim)' }}>Raw OCR vs Corrected</div>
                      <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.9rem', fontWeight: 600, marginTop: 4 }}>
                        {record.ocr?.raw_text || '—'} → {record.ocr?.corrected_text || '—'}
                      </div>
                    </div>
                    <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)' }}>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-dim)' }}>OCR Engine & Layout</div>
                      <div style={{ fontSize: '0.9rem', fontWeight: 600, marginTop: 4 }}>
                        {record.ocr?.engine} ({primary.plate_layout})
                      </div>
                    </div>
                    <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)' }}>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-dim)' }}>Detection / OCR Confidence</div>
                      <div style={{ fontSize: '0.9rem', fontWeight: 600, marginTop: 4 }}>
                        OBB: {(primary.detection_confidence * 100).toFixed(1)}% • OCR: {(primary.ocr_confidence * 100).toFixed(1)}%
                      </div>
                    </div>
                    <div style={{ padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)' }}>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-dim)' }}>Parsed RTO Components</div>
                      <div style={{ fontSize: '0.9rem', fontWeight: 600, marginTop: 4 }}>
                        State: {primary.state_code || '—'} | RTO: {primary.rto_code || '—'} | No: {primary.number || '—'}
                      </div>
                    </div>
                  </div>

                  {/* Multi-plate table if >1 plates found */}
                  {record.plates && record.plates.length > 1 && (
                    <div>
                      <h4 style={{ fontSize: '0.88rem', fontWeight: 600, marginBottom: 8 }}>All Detected Plates ({record.plates.length})</h4>
                      <div className="table-container">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Plate Number</th>
                              <th>Status</th>
                              <th>Confidence</th>
                            </tr>
                          </thead>
                          <tbody>
                            {record.plates.map((p, idx) => (
                              <tr key={idx}>
                                <td>{idx + 1}</td>
                                <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{p.formatted_plate || p.plate_number || '—'}</td>
                                <td>{p.verification_status}</td>
                                <td>{(p.confidence * 100).toFixed(1)}%</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {activeTab === 'json' && (
            <div style={{ display: 'flex', flexDirection: 'column', flex: 1 }}>
              <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 8 }}>
                <button className="btn btn-secondary" style={{ padding: '6px 12px', fontSize: '0.8rem' }} onClick={handleCopyJSON}>
                  {copied ? <Check size={14} color="var(--success)" /> : <Copy size={14} />} {copied ? 'Copied' : 'Copy JSON'}
                </button>
              </div>
              <div className="code-block" style={{ flex: 1, maxHeight: 560, overflowY: 'auto' }}>
                {JSON.stringify(record, null, 2)}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
