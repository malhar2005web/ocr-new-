import React, { useState } from 'react';
import { LayoutDashboard, FileUp, Files, Code, Car } from 'lucide-react';
import DashboardView from './components/DashboardView';
import UploadView from './components/UploadView';
import VehicleUploadView from './components/VehicleUploadView';
import VehicleDetailView from './components/VehicleDetailView';
import ExplorerView from './components/ExplorerView';
import DocumentDetailView from './components/DocumentDetailView';
import ApiDocsView from './components/ApiDocsView';

export default function App() {
  const [currentView, setCurrentView] = useState('dashboard'); // dashboard, upload, vehicle-upload, explorer, detail, vehicle-detail, apidocs
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [selectedVehicleSrNo, setSelectedVehicleSrNo] = useState(null);

  const handleSelectDocument = (id) => {
    setSelectedDocId(id);
    setSelectedVehicleSrNo(null);
    setCurrentView('detail');
  };

  const handleSelectVehicle = (srNo) => {
    setSelectedVehicleSrNo(srNo);
    setSelectedDocId(null);
    setCurrentView('vehicle-detail');
  };

  const handleNavigate = (view) => {
    setCurrentView(view);
    if (view !== 'detail') {
      setSelectedDocId(null);
    }
    if (view !== 'vehicle-detail') {
      setSelectedVehicleSrNo(null);
    }
  };

  return (
    <div className="app-container">
      {/* Sidebar Navigation */}
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img 
            src="/pcs_logo.png" 
            alt="PCS Logo" 
            className="brand-logo-img" 
          />
          <div>
            <div className="brand-title">PCS DocuIntel</div>
            <span className="brand-badge">Universal Platform</span>
          </div>
        </div>

        <ul className="nav-menu">
          <li 
            className={`nav-item ${currentView === 'dashboard' ? 'active' : ''}`}
            onClick={() => handleNavigate('dashboard')}
          >
            <LayoutDashboard size={18} /> Dashboard
          </li>
          <li 
            className={`nav-item ${currentView === 'upload' ? 'active' : ''}`}
            onClick={() => handleNavigate('upload')}
          >
            <FileUp size={18} /> Ingest Document
          </li>
          <li 
            className={`nav-item ${currentView === 'vehicle-upload' ? 'active' : ''}`}
            onClick={() => handleNavigate('vehicle-upload')}
          >
            <Car size={18} /> Vehicle Image
          </li>
          <li 
            className={`nav-item ${currentView === 'explorer' || currentView === 'detail' || currentView === 'vehicle-detail' ? 'active' : ''}`}
            onClick={() => handleNavigate('explorer')}
          >
            <Files size={18} /> Document Explorer
          </li>
          <li 
            className={`nav-item ${currentView === 'apidocs' ? 'active' : ''}`}
            onClick={() => handleNavigate('apidocs')}
          >
            <Code size={18} /> API Reference
          </li>
        </ul>
      </aside>

      {/* Main Content View */}
      <main className="main-content">
        {currentView === 'dashboard' && (
          <DashboardView 
            onNavigate={handleNavigate} 
            onSelectDocument={handleSelectDocument}
            onSelectVehicle={handleSelectVehicle}
          />
        )}

        {currentView === 'upload' && (
          <UploadView 
            onSelectDocument={handleSelectDocument} 
          />
        )}

        {currentView === 'vehicle-upload' && (
          <VehicleUploadView 
            onSelectVehicle={handleSelectVehicle} 
          />
        )}

        {currentView === 'explorer' && (
          <ExplorerView 
            onSelectDocument={handleSelectDocument}
            onSelectVehicle={handleSelectVehicle}
          />
        )}

        {currentView === 'detail' && selectedDocId && (
          <DocumentDetailView 
            documentId={selectedDocId} 
            onBack={() => handleNavigate('explorer')} 
          />
        )}

        {currentView === 'vehicle-detail' && selectedVehicleSrNo && (
          <VehicleDetailView 
            srNo={selectedVehicleSrNo} 
            onBack={() => handleNavigate('explorer')} 
          />
        )}

        {currentView === 'apidocs' && (
          <ApiDocsView />
        )}
      </main>
    </div>
  );
}
