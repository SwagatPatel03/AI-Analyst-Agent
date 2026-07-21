import { AlertTriangle, BarChart3, CheckCircle2, GitBranch, Info } from 'lucide-react';
import type { Predictions } from '../types';

interface ForecastingResultsProps {
  result: Predictions;
}

const modelLabel = (model: string) =>
  model
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');

const ForecastingResults: React.FC<ForecastingResultsProps> = ({ result }) => {
  const isForecast = result.analysis_mode === 'forecast' && result.sufficient_for_forecast;

  return (
    <div className="space-y-6">
      <section className={`rounded-xl border p-6 shadow-md ${isForecast ? 'border-green-200 bg-green-50' : 'border-amber-200 bg-amber-50'}`}>
        <div className="flex items-start gap-3">
          {isForecast ? (
            <CheckCircle2 className="mt-1 h-6 w-6 flex-none text-green-700" />
          ) : (
            <GitBranch className="mt-1 h-6 w-6 flex-none text-amber-700" />
          )}
          <div>
            <h3 className="text-xl font-bold text-gray-900">
              {isForecast ? 'Validated revenue forecast' : 'Revenue scenario projection'}
            </h3>
            <p className="mt-1 text-sm text-gray-700">
              Based on {result.data_points} {result.data_frequency} periods.{' '}
              {isForecast
                ? `${modelLabel(result.selected_model ?? '')} beat the naive baseline in walk-forward validation.`
                : 'The available evidence does not support labeling these paths as a forecast.'}
            </p>
          </div>
        </div>
      </section>

      {isForecast && result.forecast && result.forecast.length > 0 && (
        <section className="rounded-xl bg-white p-6 shadow-md">
          <h3 className="mb-4 flex items-center text-xl font-bold text-gray-900">
            <BarChart3 className="mr-2 h-6 w-6 text-green-600" />
            Revenue forecast
          </h3>
          <div className="space-y-3">
            {result.forecast.map((point) => (
              <div key={String(point.period)} className="flex items-center justify-between rounded-lg border border-green-200 bg-green-50 p-4">
                <div>
                  <p className="font-semibold text-gray-900">{point.period}</p>
                  <p className="text-sm text-gray-600">
                    Period growth: {point.growth_rate === null ? 'N/A' : `${point.growth_rate}%`}
                  </p>
                </div>
                <p className="text-xl font-bold text-green-700">
                  {point.value.toLocaleString()} {point.currency ?? ''}
                </p>
              </div>
            ))}
          </div>
        </section>
      )}

      {!isForecast && result.scenarios.length > 0 && (
        <section className="rounded-xl bg-white p-6 shadow-md">
          <h3 className="mb-2 text-xl font-bold text-gray-900">Conditional revenue paths</h3>
          <p className="mb-5 text-sm text-gray-600">These cases are illustrations, not probability-weighted outcomes.</p>
          <div className="grid gap-4 lg:grid-cols-3">
            {result.scenarios.map((scenario) => (
              <div key={scenario.name} className="rounded-lg border border-gray-200 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="font-bold capitalize text-gray-900">{scenario.name}</h4>
                  <span className="rounded-full bg-gray-100 px-2 py-1 text-xs font-semibold text-gray-700">
                    {scenario.growth_rate}% / period
                  </span>
                </div>
                <div className="mt-4 space-y-2">
                  {scenario.projections.map((point) => (
                    <div key={String(point.period)} className="flex justify-between gap-4 text-sm">
                      <span className="text-gray-600">{point.period}</span>
                      <span className="font-semibold text-gray-900">{point.value.toLocaleString()}</span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {result.validation && result.validation.length > 0 && (
        <section className="rounded-xl bg-white p-6 shadow-md">
          <h3 className="mb-1 text-xl font-bold text-gray-900">Walk-forward validation</h3>
          <p className="mb-4 text-sm text-gray-600">Lower error is better. MAE is the model-selection metric.</p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-gray-600">
                  <th className="px-3 py-2 font-semibold">Method</th>
                  <th className="px-3 py-2 font-semibold">MAE</th>
                  <th className="px-3 py-2 font-semibold">MAPE</th>
                  <th className="px-3 py-2 font-semibold">Folds</th>
                </tr>
              </thead>
              <tbody>
                {result.validation.map((row) => (
                  <tr key={row.model} className="border-b border-gray-100 text-gray-800">
                    <td className="px-3 py-3 font-medium">{modelLabel(row.model)}</td>
                    <td className="px-3 py-3">{row.mae.toLocaleString()}</td>
                    <td className="px-3 py-3">{row.mape === null ? 'N/A' : `${row.mape}%`}</td>
                    <td className="px-3 py-3">{row.walk_forward_folds}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {(result.warnings.length > 0 || result.assumptions.length > 0) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {result.warnings.length > 0 && (
            <section className="rounded-xl border border-amber-200 bg-amber-50 p-5">
              <h3 className="mb-3 flex items-center font-bold text-amber-900">
                <AlertTriangle className="mr-2 h-5 w-5" /> Warnings
              </h3>
              <ul className="space-y-2 text-sm text-amber-900">
                {result.warnings.map((warning) => <li key={warning}>• {warning}</li>)}
              </ul>
            </section>
          )}
          {result.assumptions.length > 0 && (
            <section className="rounded-xl border border-blue-200 bg-blue-50 p-5">
              <h3 className="mb-3 flex items-center font-bold text-blue-900">
                <Info className="mr-2 h-5 w-5" /> Assumptions
              </h3>
              <ul className="space-y-2 text-sm text-blue-900">
                {result.assumptions.map((assumption) => <li key={assumption}>• {assumption}</li>)}
              </ul>
            </section>
          )}
        </div>
      )}
    </div>
  );
};

export default ForecastingResults;
