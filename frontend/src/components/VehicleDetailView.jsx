import React, { useState, useEffect } from 'react';
import { ArrowLeft, Car, Code, Copy, Check, Download, ShieldCheck, ZoomIn, FileText, Edit3, X, Save } from 'lucide-react';
import { api } from '../services/api';
import { copyTextToClipboard } from '../services/clipboard';

export default function VehicleDetailView({ srNo, onBack }) {
  const [record, setRecord] = useState(null);
  const [structuredData, setStructuredData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState('structured'); // structured, result, json
  const [copied, setCopied] = useState(false);

  // Manual Review Modal State
  const [showReviewModal, setShowReviewModal] = useState(false);
  const [savingReview, setSavingReview] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const [reviewForm, setReviewForm] = useState({
    plate_index: 0,
    plate_number: '',
    formatted_plate: '',
    state_code: '',
    rto_code: '',
    series: '',
    number: '',
    plate_layout: 'two_line',
    verification_status: 'manually_verified',
  });

  const loadVehicleData = async () => {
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

  useEffect(() => {
    loadVehicleData();
  }, [srNo]);

  const openReviewForm = () => {
    const p = record?.data || {};
    setReviewError('');
    setReviewForm({
      plate_index: 0,
      plate_number: p.plate_number || '',
      formatted_plate: p.formatted_plate || '',
      state_code: p.state_code || '',
      rto_code: p.rto_code || '',
      series: p.series || '',
      number: p.number || '',
      plate_layout: p.plate_layout || 'two_line',
      verification_status: 'manually_verified',
    });
    setShowReviewModal(true);
  };

  const parsePlateComponents = (rawVal) => {
    const clean = (rawVal || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    const mStd = clean.match(/^([A-Z]{2})([0-9]{1,2})([A-Z]{0,3})([0-9]{4})$/);
    if (mStd) {
      const [, st, rto, ser, num] = mStd;
      return {
        plate_number: clean,
        formatted_plate: [st, rto, ser, num].filter(Boolean).join(' '),
        state_code: st,
        rto_code: rto,
        series: ser,
        number: num,
      };
    }
    const mBh = clean.match(/^([0-9]{2})(BH)([0-9]{4})([A-Z]{1,2})$/);
    if (mBh) {
      const [, yr, bh, num, ser] = mBh;
      return {
        plate_number: clean,
        formatted_plate: `${yr} ${bh} ${num} ${ser}`,
        state_code: bh,
        rto_code: yr,
        series: ser,
        number: num,
      };
    }
    return null;
  };

  const handlePlateNumberChange = (val) => {
    const upper = val.toUpperCase();
    const parsed = parsePlateComponents(upper);
    if (parsed) {
      setReviewForm(prev => ({ ...prev, ...parsed }));
    } else {
      setReviewForm(prev => ({
        ...prev,
        plate_number: upper,
        formatted_plate: upper,
      }));
    }
  };

  const handleFormattedPlateChange = (val) => {
    const upper = val.toUpperCase();
    const clean = upper.replace(/[^A-Z0-9]/g, '');
    const parsed = parsePlateComponents(clean);
    if (parsed) {
      setReviewForm(prev => ({
        ...prev,
        ...parsed,
        formatted_plate: upper,
      }));
    } else {
      setReviewForm(prev => ({
        ...prev,
        formatted_plate: upper,
        plate_number: clean,
      }));
    }
  };

  const handleComponentChange = (field, val) => {
    const cleanVal = val.toUpperCase().replace(/[^A-Z0-9]/g, '');
    setReviewForm(prev => {
      const next = { ...prev, [field]: cleanVal };
      const parts = [next.state_code, next.rto_code, next.series, next.number]
        .map(x => (x || '').trim().toUpperCase())
        .filter(Boolean);
      if (parts.length > 0) {
        next.plate_number = parts.join('');
        next.formatted_plate = parts.join(' ');
      }
      return next;
    });
  };

  const handleAutoSplitPlate = () => {
    const parsed = parsePlateComponents(reviewForm.plate_number);
    if (parsed) {
      setReviewForm(prev => ({ ...prev, ...parsed }));
    }
  };

  const handleSaveReview = async (e) => {
    e.preventDefault();
    if (!reviewForm.plate_number.trim()) {
      setReviewError('Plate Number is required.');
      return;
    }
    setSavingReview(true);
    setReviewError('');
    try {
      const updated = await api.submitVehicleReview(srNo, reviewForm);
      setRecord(updated);
      const structRes = await api.getVehicleStructured(srNo).catch(() => null);
      setStructuredData(structRes);
      setShowReviewModal(false);
    } catch (err) {
      setReviewError(err.message || 'Failed to save manual review.');
    } finally {
      setSavingReview(false);
    }
  };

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
  const primaryValid = primary?.verification_status === 'format_valid' || primary?.verification_status === 'manually_verified';

  return (
    <div className="animate-fade-in">
      {/* Top Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20, flexWrap: 'wrap', gap: 12 }}>
        <button className="btn btn-secondary" onClick={onBack}>
          <ArrowLeft size={16} /> Back
        </button>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={openReviewForm}
            className={`badge badge-${badgeClass}`}
            style={{ cursor: 'pointer', fontFamily: 'inherit' }}
            title="Click to open Manual Review & Edit form"
          >
            {(record.status || 'completed').replace(/_/g, ' ')} <Edit3 size={12} />
          </button>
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
                  <div style={{ marginBottom: 14 }}>
                    No license plate was detected in this image (<code>YOLO26n-OBB</code>, conf threshold 0.20).
                  </div>
                  <button className="btn btn-primary" onClick={openReviewForm}>
                    <Edit3 size={15} /> Enter Plate Number Manually
                  </button>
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
                      <button
                        type="button"
                        onClick={openReviewForm}
                        className={`badge badge-${primaryValid ? 'completed' : 'review_needed'}`}
                        style={{ cursor: 'pointer', fontFamily: 'inherit' }}
                        title="Click to manually review or correct fields"
                      >
                        <ShieldCheck size={14} /> {primary.verification_status?.replace(/_/g, ' ')} <Edit3 size={12} />
                      </button>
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

      {/* Manual Review & Correction Modal */}
      {showReviewModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.55)',
            backdropFilter: 'blur(3px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: 20,
          }}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: 640,
              maxHeight: '92vh',
              overflowY: 'auto',
              padding: 24,
              position: 'relative',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
              <div>
                <h2 style={{ fontSize: '1.2rem', fontWeight: 700 }}>Manual Review & Correction (SR #{record.sr_no})</h2>
                <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 2 }}>
                  Inspect the cropped plate below and update every field manually.
                </p>
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: 6 }}
                onClick={() => setShowReviewModal(false)}
              >
                <X size={16} />
              </button>
            </div>

            {/* Plate Preview Reference Inside Form */}
            {primary && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 18, padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-subtle)' }}>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-dim)', fontWeight: 600, marginBottom: 6 }}>Preprocessed OCR Input</div>
                  <img
                    src={api.getVehicleCropUrl(srNo, 0, 'preprocessed')}
                    alt="Preprocessed Crop"
                    style={{ maxWidth: '100%', maxHeight: 88, objectFit: 'contain', borderRadius: 4 }}
                  />
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center', fontSize: '0.82rem', gap: 4 }}>
                  <div><span style={{ color: 'var(--text-dim)' }}>Filename:</span> <strong>{record.filename}</strong></div>
                  <div><span style={{ color: 'var(--text-dim)' }}>Raw OCR:</span> <code style={{ fontWeight: 700 }}>{record.ocr?.raw_text || '—'}</code></div>
                  <div><span style={{ color: 'var(--text-dim)' }}>OCR Engine:</span> {record.ocr?.engine || '—'}</div>
                </div>
              </div>
            )}

            <form onSubmit={handleSaveReview} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {/* Each Field Row: Label on Left, Editable Input on Right */}
              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Plate Number *</label>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    type="text"
                    className="form-input"
                    value={reviewForm.plate_number}
                    onChange={(e) => handlePlateNumberChange(e.target.value)}
                    placeholder="e.g. MH01EE9714"
                    style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, flex: 1 }}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: '6px 10px', fontSize: '0.78rem', whiteSpace: 'nowrap' }}
                    onClick={handleAutoSplitPlate}
                    title="Auto-fill State, RTO, Series, Number & Formatted Plate"
                  >
                    Auto-Split
                  </button>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Formatted Plate</label>
                <input
                  type="text"
                  className="form-input"
                  value={reviewForm.formatted_plate}
                  onChange={(e) => handleFormattedPlateChange(e.target.value)}
                  placeholder="e.g. MH 01 EE 9714"
                  style={{ fontFamily: 'var(--font-mono)' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>State Code</label>
                <input
                  type="text"
                  className="form-input"
                  value={reviewForm.state_code}
                  onChange={(e) => handleComponentChange('state_code', e.target.value)}
                  placeholder="e.g. MH"
                  style={{ fontFamily: 'var(--font-mono)' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>RTO Code</label>
                <input
                  type="text"
                  className="form-input"
                  value={reviewForm.rto_code}
                  onChange={(e) => handleComponentChange('rto_code', e.target.value)}
                  placeholder="e.g. 01"
                  style={{ fontFamily: 'var(--font-mono)' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Series</label>
                <input
                  type="text"
                  className="form-input"
                  value={reviewForm.series}
                  onChange={(e) => handleComponentChange('series', e.target.value)}
                  placeholder="e.g. EE"
                  style={{ fontFamily: 'var(--font-mono)' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Registration No</label>
                <input
                  type="text"
                  className="form-input"
                  value={reviewForm.number}
                  onChange={(e) => handleComponentChange('number', e.target.value)}
                  placeholder="e.g. 9714"
                  style={{ fontFamily: 'var(--font-mono)' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Plate Layout</label>
                <select
                  className="form-select"
                  value={reviewForm.plate_layout}
                  onChange={(e) => setReviewForm(prev => ({ ...prev, plate_layout: e.target.value }))}
                >
                  <option value="single_line">Single Line</option>
                  <option value="two_line">Two Line</option>
                </select>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr', gap: 12, alignItems: 'center' }}>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main)' }}>Verification Status</label>
                <select
                  className="form-select"
                  value={reviewForm.verification_status}
                  onChange={(e) => setReviewForm(prev => ({ ...prev, verification_status: e.target.value }))}
                >
                  <option value="manually_verified">Manually Verified (Approve)</option>
                  <option value="format_valid">Format Valid (Approve)</option>
                  <option value="needs_review">Needs Review</option>
                </select>
              </div>

              {reviewError && (
                <div style={{ padding: '8px 12px', borderRadius: 6, background: 'var(--error-bg)', color: 'var(--error)', fontSize: '0.84rem' }}>
                  {reviewError}
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 10, paddingTop: 14, borderTop: '1px solid var(--border-subtle)' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setShowReviewModal(false)}
                  disabled={savingReview}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={savingReview}>
                  <Save size={15} /> {savingReview ? 'Saving...' : 'Save & Verify'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
