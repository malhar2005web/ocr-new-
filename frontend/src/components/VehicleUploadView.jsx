import React, { useState, useRef } from 'react';
import { Car, CheckCircle2, AlertCircle, Loader2, ArrowRight, Eye, Trash2, Plus } from 'lucide-react';
import { api } from '../services/api';

export default function VehicleUploadView({ onSelectVehicle }) {
  const [dragActive, setDragActive] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [uploadProgress, setUploadProgress] = useState({});
  const [isUploading, setIsUploading] = useState(false);
  const inputRef = useRef(null);

  const handleDrag = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      addFiles(Array.from(e.dataTransfer.files));
    }
  };

  const handleChange = (e) => {
    if (e.target.files && e.target.files.length > 0) {
      addFiles(Array.from(e.target.files));
    }
  };

  const addFiles = (newFiles) => {
    const valid = newFiles.filter(f => {
      const ext = f.name.split('.').pop().toLowerCase();
      return ['jpg', 'jpeg', 'png', 'tiff', 'tif', 'bmp', 'webp'].includes(ext);
    });
    setSelectedFiles(prev => [...prev, ...valid]);
  };

  const removeFile = (index) => {
    setSelectedFiles(prev => prev.filter((_, i) => i !== index));
  };

  const processAllFiles = async () => {
    if (selectedFiles.length === 0) return;
    setIsUploading(true);

    for (let i = 0; i < selectedFiles.length; i++) {
      const file = selectedFiles[i];
      const fileKey = `${file.name}-${i}`;

      setUploadProgress(prev => ({
        ...prev,
        [fileKey]: { status: 'uploading', message: 'Detecting license plate with YOLO26n-OBB...' }
      }));

      try {
        const response = await api.uploadVehicleImage(file, true);
        const plateText = response.data?.formatted_plate || response.data?.plate_number || 'No Plate Detected';
        setUploadProgress(prev => ({
          ...prev,
          [fileKey]: {
            status: 'completed',
            sr_no: response.sr_no,
            plate: plateText,
            validation_status: response.status || 'completed',
            message: 'Detection completed successfully!'
          }
        }));
      } catch (err) {
        setUploadProgress(prev => ({
          ...prev,
          [fileKey]: {
            status: 'error',
            message: err.message || 'ANPR extraction failed'
          }
        }));
      }
    }
    setIsUploading(false);
  };

  return (
    <div className="animate-fade-in" style={{ maxWidth: 900, margin: '0 auto' }}>
      <div className="page-header" style={{ textAlign: 'center' }}>
        <h1 className="page-title">Vehicle Number Plate Recognition</h1>
        <p className="page-desc">
          Upload vehicle photos (cars, bikes, trucks, CCTV shots) to crop the number plate via YOLO26n-OBB and extract registration JSON.
        </p>
      </div>

      {/* Drag & Drop Upload Zone (Identical to Ingest Document UI) */}
      <div 
        className={`upload-dropzone ${dragActive ? 'drag-active' : ''}`}
        onDragEnter={handleDrag}
        onDragLeave={handleDrag}
        onDragOver={handleDrag}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
      >
        <input 
          ref={inputRef}
          type="file" 
          multiple 
          accept=".png,.jpg,.jpeg,.tiff,.tif,.bmp,.webp"
          style={{ display: 'none' }}
          onChange={handleChange}
        />
        <div className="plus-upload-wrapper">
          <div className="dotted-ring">
            <div className="plus-btn-circle">
              <Plus size={46} strokeWidth={2.4} />
            </div>
          </div>
        </div>

        <div style={{ marginTop: 22 }}>
          <div style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-main)', marginBottom: 4 }}>
            Click or drag vehicle photos here to upload
          </div>
          <div style={{ color: 'var(--text-dim)', fontSize: '0.82rem' }}>
            Supports JPG, PNG, WEBP, BMP, TIFF (Single & 2-Line Indian HSRP / Commercial Plates)
          </div>
        </div>
      </div>

      {/* Selected File Queue */}
      {selectedFiles.length > 0 && (
        <div className="card" style={{ marginTop: 28 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18 }}>
            <h3 style={{ fontSize: '1.05rem', fontWeight: 600 }}>
              Vehicle Photos Ready ({selectedFiles.length})
            </h3>
            {!isUploading && (
              <button className="btn btn-primary" onClick={processAllFiles}>
                Detect Number Plates ({selectedFiles.length}) <ArrowRight size={16} />
              </button>
            )}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {selectedFiles.map((file, idx) => {
              const fileKey = `${file.name}-${idx}`;
              const progress = uploadProgress[fileKey];

              return (
                <div 
                  key={fileKey}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '14px 18px',
                    background: 'var(--bg-subtle)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: 'var(--radius-md)'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                    <div style={{ padding: '6px 10px', borderRadius: 6, background: 'rgba(99, 102, 241, 0.14)', color: 'var(--primary)', fontWeight: 700, fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: 5 }}>
                      <Car size={14} /> IMG
                    </div>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: '0.92rem' }}>{file.name}</div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--text-dim)' }}>
                        {(file.size / 1024).toFixed(1)} KB • {file.type || 'image/*'}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                    {!progress && !isUploading && (
                      <button 
                        className="btn btn-secondary" 
                        style={{ padding: 6, border: 'none' }}
                        onClick={() => removeFile(idx)}
                      >
                        <Trash2 size={16} color="var(--text-dim)" />
                      </button>
                    )}

                    {progress?.status === 'uploading' && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--primary)', fontSize: '0.85rem' }}>
                        <Loader2 size={16} className="spin" /> Detecting Plate...
                      </div>
                    )}

                    {progress?.status === 'completed' && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: '0.85rem', padding: '4px 10px', borderRadius: 6, background: 'var(--tiffany-tint)', color: 'var(--tiffany-deep)' }}>
                          {progress.plate}
                        </span>
                        <span className={`badge badge-${progress.validation_status === 'completed' ? 'completed' : 'review_needed'}`}>
                          <CheckCircle2 size={13} /> #{progress.sr_no}
                        </span>
                        <button 
                          className="btn btn-primary"
                          style={{ padding: '6px 12px', fontSize: '0.82rem' }}
                          onClick={() => onSelectVehicle(progress.sr_no)}
                        >
                          <Eye size={14} /> View Result
                        </button>
                      </div>
                    )}

                    {progress?.status === 'error' && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--error)', fontSize: '0.85rem' }}>
                        <AlertCircle size={16} /> {progress.message}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
