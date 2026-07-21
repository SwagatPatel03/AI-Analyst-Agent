import { TrendingUp } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { reportService } from '../../services/reportService';
import type { Predictions, Report } from '../../types';
import { getErrorMessage } from '../../utils/helpers';
import ForecastingResults from '../ForecastingResults';
import { SkeletonCard, SkeletonChart } from '../Skeleton';
import './PredictionsPage.css';
import ReportLayout from './ReportLayout';

const PredictionsPage: React.FC = () => {
  const { reportId } = useParams();
  const [report, setReport] = useState<Report | null>(null);
  const [predictions, setPredictions] = useState<Predictions | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  useEffect(() => {
    if (!reportId) return;

    const fetchReport = async () => {
      try {
        setLoading(true);
        const reports = await reportService.getReports();
        const foundReport = reports.reports.find((item: Report) => item.id.toString() === reportId);
        if (!foundReport) return;

        setReport(foundReport);
        try {
          const data = await reportService.getPredictions(Number.parseInt(reportId, 10));
          setPredictions(data.predictions);
        } catch (err) {
          console.error('Failed to load projection analysis:', err);
        }
      } catch (err) {
        console.error('Failed to fetch report:', err);
        setError('Failed to load report');
      } finally {
        setLoading(false);
      }
    };

    void fetchReport();
  }, [reportId]);

  const generatePredictions = async () => {
    if (!reportId) return;
    try {
      setGenerating(true);
      setError('');
      setSuccess('');
      const data = await reportService.generatePredictions(Number.parseInt(reportId, 10));
      setPredictions(data.predictions);
      setSuccess('Projection analysis generated successfully.');
    } catch (err) {
      setError(`Failed to analyze revenue history: ${getErrorMessage(err)}`);
    } finally {
      setGenerating(false);
    }
  };

  if (loading || !report) {
    return (
      <div className="predictions-page">
        <SkeletonCard />
        <div style={{ marginTop: '2rem' }}>
          <SkeletonChart height="350px" showLegend />
        </div>
        <div style={{ marginTop: '2rem' }}>
          <SkeletonCard />
        </div>
      </div>
    );
  }

  const hasCurrentContract = predictions?.analysis_mode !== undefined;

  return (
    <ReportLayout report={report}>
      <div className="predictions-page">
        {error && <div className="predictions-alert predictions-alert-error">{error}</div>}
        {success && <div className="predictions-alert predictions-alert-success">{success}</div>}

        {generating ? (
          <div className="predictions-empty-state">
            <div className="loading-spinner-large">
              <div className="spinner-ring-large" />
              <div className="spinner-ring-large spinner-animated" />
            </div>
            <p className="predictions-empty-title">Evaluating revenue history...</p>
            <p className="predictions-empty-text">Testing whether the evidence supports a forecast</p>
          </div>
        ) : hasCurrentContract && predictions ? (
          <ForecastingResults result={predictions} />
        ) : (
          <div className="predictions-empty-state">
            <TrendingUp className="predictions-empty-icon" />
            <p className="predictions-empty-title">
              {predictions ? 'Stored analysis uses the previous format' : 'No projection analysis generated yet'}
            </p>
            <p className="predictions-empty-text">
              Evaluate the revenue history for scenarios or a validated forecast
            </p>
            <button
              onClick={generatePredictions}
              disabled={generating}
              className="predictions-generate-btn"
            >
              <TrendingUp className="h-6 w-6" />
              <span>Analyze Revenue History</span>
            </button>
          </div>
        )}
      </div>
    </ReportLayout>
  );
};

export default PredictionsPage;
