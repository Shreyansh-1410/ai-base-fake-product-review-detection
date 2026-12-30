import React, { useState, useEffect } from 'react';
import {
  Link2,
  Upload,
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  X,
  Clipboard,
  ClipboardCheck,
  FileSpreadsheet
} from 'lucide-react';
import { reviewApi } from '../services/api';

export default function HomePage({ onStartAnalysis }) {
  const [productLink, setProductLink] = useState('');
  const [inputMode, setInputMode] = useState('link'); // 'link' | 'csv'
  const [samples, setSamples] = useState([]);
  const [isLoading, setIsLoading] = useState(false);
  const [activeSampleId, setActiveSampleId] = useState(null);
  const [error, setError] = useState(null);
  const [copiedLinkNotice, setCopiedLinkNotice] = useState(false);

  // CSV Upload State
  const [pastedName, setPastedName] = useState('');
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadFileName, setUploadFileName] = useState('');

  useEffect(() => {
    reviewApi.getSampleProducts()
      .then(res => setSamples(res.samples || []))
      .catch(err => console.warn("Could not fetch samples:", err));
  }, []);

  const handleLinkSubmit = async (e) => {
    if (e) e.preventDefault();
    const link = productLink.trim();
    if (!link) {
      setError("Paste a valid Amazon India or Flipkart product link to continue.");
      return;
    }

    setIsLoading(true);
    setActiveSampleId(null);
    setError(null);

    try {
      const analysisData = await reviewApi.analyzeProductUrl({
        product_url: link,
        model_name: "Logistic Regression"
      });
      onStartAnalysis(analysisData);
    } catch (err) {
      console.error("Link Analysis failed:", err);
      const data = err.response?.data;
      let msg = "";
      if (typeof data?.detail === 'string') {
        msg = data.detail;
      } else if (data?.detail?.message) {
        msg = data.detail.message;
      } else if (data?.message) {
        msg = data.message;
      } else {
        msg = err.message || "Could not extract reviews. Please verify the link.";
      }
      setError(msg);
    } finally {
      setIsLoading(false);
    }
  };

  const handlePasteFromClipboard = async () => {
    try {
      if (navigator.clipboard && navigator.clipboard.readText) {
        const text = await navigator.clipboard.readText();
        if (text && text.trim()) {
          setProductLink(text.trim());
          setError(null);
          setCopiedLinkNotice(true);
          setTimeout(() => setCopiedLinkNotice(false), 2500);
        } else {
          setError("Clipboard is empty. Copy a product link first.");
        }
      } else {
        setError("Clipboard access is unavailable here. Press Ctrl+V to paste.");
      }
    } catch (err) {
      console.warn("Clipboard read error:", err);
      setError("Could not read clipboard. Press Ctrl+V inside the input box.");
    }
  };

  const handleSelectSample = async (sample) => {
    setProductLink(sample.url);
    setInputMode('link');
    setError(null);
    setIsLoading(true);
    setActiveSampleId(sample.id || sample.url);
    try {
      const analysisData = await reviewApi.analyzeProductUrl({
        product_url: sample.url,
        model_name: "Logistic Regression"
      });
      onStartAnalysis(analysisData);
    } catch (err) {
      console.error("Failed to analyze sample:", err);
      setError("Failed to analyze sample link: " + (err.response?.data?.detail || err.message));
    } finally {
      setIsLoading(false);
      setActiveSampleId(null);
    }
  };

  const handleFileUpload = async (e) => {
    e.preventDefault();
    if (!uploadFile) {
      setError("Select a .csv or .xlsx review file first.");
      return;
    }

    setIsLoading(true);
    setError(null);

    const formData = new FormData();
    formData.append('file', uploadFile);
    formData.append('product_name', pastedName || 'Uploaded Review Dataset');
    formData.append('model_name', 'Logistic Regression');

    try {
      const analysisData = await reviewApi.uploadFile(formData);
      onStartAnalysis(analysisData);
    } catch (err) {
      console.error("CSV upload analysis failed:", err);
      setError(err.response?.data?.detail || err.message || "Failed to parse file.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="max-w-5xl mx-auto pt-4 sm:pt-8 pb-12">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-12 items-start">
        {/* Main Input Column */}
        <section className="lg:col-span-7 space-y-6">
          <div className="space-y-3">
            <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              Amazon India &middot; Flipkart &middot; Share Links
            </p>
            <h1 className="text-3xl sm:text-[40px] font-bold tracking-tight text-slate-900 leading-[1.12]">
              Check whether product reviews are worth trusting.
            </h1>
            <p className="text-[15px] text-slate-600 leading-relaxed max-w-xl">
              Drop a store URL or upload a review export to separate real buyer feedback from duplicate text, rating mismatches, and promotional noise.
            </p>
          </div>

          {/* Underline Mode Switcher */}
          <div className="border-b border-slate-200 flex items-center gap-6">
            <button
              type="button"
              onClick={() => { setInputMode('link'); setError(null); }}
              className={`pb-3 -mb-px flex items-center gap-2 text-sm font-semibold border-b-2 transition cursor-pointer ${
                inputMode === 'link'
                  ? 'border-slate-900 text-slate-900'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              <Link2 className="w-4 h-4" />
              <span>Product URL</span>
            </button>
            <button
              type="button"
              onClick={() => { setInputMode('csv'); setError(null); }}
              className={`pb-3 -mb-px flex items-center gap-2 text-sm font-semibold border-b-2 transition cursor-pointer ${
                inputMode === 'csv'
                  ? 'border-slate-900 text-slate-900'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              <Upload className="w-4 h-4" />
              <span>Upload CSV / Excel</span>
            </button>
          </div>

          {/* Inline Error Alert */}
          {error && (
            <div className="p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-xs flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
              <div className="flex-1 leading-relaxed space-y-2">
                <p>{error}</p>
                {inputMode === 'link' && /csv|captcha|short link|amazon/i.test(error) && (
                  <button
                    type="button"
                    onClick={() => { setInputMode('csv'); setError(null); }}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white border border-red-200 text-red-700 hover:bg-red-100/60 font-semibold transition cursor-pointer"
                  >
                    <Upload className="w-3.5 h-3.5" />
                    <span>Upload CSV / Excel instead</span>
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={() => setError(null)}
                className="text-red-500 hover:text-red-700 cursor-pointer"
                aria-label="Dismiss error"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          )}

          {/* Clipboard Confirmation */}
          {copiedLinkNotice && (
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
              <ClipboardCheck className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>Link pasted from clipboard.</span>
            </div>
          )}

          {/* Mode 1: URL Form */}
          {inputMode === 'link' && (
            <form onSubmit={handleLinkSubmit} className="space-y-3">
              <label htmlFor="product-url-input" className="block text-xs font-semibold text-slate-700">
                Paste product link
              </label>

              <div className="flex items-center bg-white border border-slate-300 rounded-lg px-3.5 focus-within:border-slate-900 focus-within:ring-2 focus-within:ring-slate-900/10 transition">
                <Link2 className="w-4 h-4 text-slate-400 shrink-0" />
                <input
                  id="product-url-input"
                  type="url"
                  value={productLink}
                  onChange={(e) => { setProductLink(e.target.value); setError(null); }}
                  placeholder="https://www.amazon.in/... or https://dl.flipkart.com/s/..."
                  className="w-full py-3 px-2.5 bg-transparent text-sm text-slate-900 placeholder-slate-400 focus:outline-none"
                  required
                />
                {productLink && (
                  <button
                    type="button"
                    onClick={() => setProductLink('')}
                    className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
                    title="Clear"
                    aria-label="Clear link"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2.5 pt-1">
                <button
                  type="submit"
                  disabled={isLoading || !productLink.trim()}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold transition disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
                >
                  {isLoading && !activeSampleId ? (
                    <>
                      <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                      <span>Checking reviews...</span>
                    </>
                  ) : (
                    <>
                      <span>Analyze reviews</span>
                      <ArrowRight className="w-4 h-4" />
                    </>
                  )}
                </button>

                <button
                  type="button"
                  onClick={handlePasteFromClipboard}
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-lg bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 text-sm font-medium transition cursor-pointer"
                >
                  <Clipboard className="w-4 h-4 text-slate-500" />
                  <span>Paste link</span>
                </button>
              </div>

              <p className="pt-2 text-xs text-slate-500 font-mono leading-relaxed">
                Works with amazon.in/dp/..., flipkart.com/.../p/..., amzn.to/..., dl.flipkart.com/s/...
              </p>
            </form>
          )}

          {/* Mode 2: CSV Upload Form */}
          {inputMode === 'csv' && (
            <form onSubmit={handleFileUpload} className="space-y-4">
              <div>
                <label htmlFor="csv-product-name" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Product name (optional)
                </label>
                <input
                  id="csv-product-name"
                  type="text"
                  value={pastedName}
                  onChange={(e) => setPastedName(e.target.value)}
                  placeholder="e.g. Sony WH-1000XM4 Headphones"
                  className="w-full px-3.5 py-2.5 rounded-lg bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10"
                />
              </div>

              <div>
                <label htmlFor="csv-file-input" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Review spreadsheet (.csv, .xlsx)
                </label>
                <label
                  htmlFor="csv-file-input"
                  className="flex items-center gap-3 p-4 rounded-lg bg-white border border-dashed border-slate-300 hover:border-slate-500 transition cursor-pointer"
                >
                  <div className="w-9 h-9 rounded-md bg-slate-100 flex items-center justify-center shrink-0">
                    <FileSpreadsheet className="w-5 h-5 text-slate-600" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-800 truncate">
                      {uploadFileName || 'Choose a file from your computer'}
                    </p>
                    <p className="text-xs text-slate-500">
                      Required columns: <span className="font-mono">review_text</span>, <span className="font-mono">rating</span>
                    </p>
                  </div>
                  <input
                    id="csv-file-input"
                    type="file"
                    accept=".csv, .xlsx, .xls"
                    onChange={(e) => {
                      if (e.target.files && e.target.files[0]) {
                        setUploadFile(e.target.files[0]);
                        setUploadFileName(e.target.files[0].name);
                        setError(null);
                      }
                    }}
                    className="hidden"
                  />
                </label>
              </div>

              <button
                type="submit"
                disabled={isLoading || !uploadFile}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold transition disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
              >
                {isLoading ? (
                  <>
                    <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                    <span>Analyzing file...</span>
                  </>
                ) : (
                  <>
                    <span>Analyze file</span>
                    <ArrowRight className="w-4 h-4" />
                  </>
                )}
              </button>
            </form>
          )}
        </section>

        {/* Secondary Column: Quick Sample Listings */}
        <aside className="lg:col-span-5 lg:border-l lg:border-slate-200 lg:pl-8 space-y-5">
          <div className="space-y-1">
            <h2 className="text-xs font-mono font-semibold uppercase tracking-[0.1em] text-slate-500">
              Try a listing
            </h2>
            <p className="text-xs text-slate-500">
              Jump straight into a report without copying a link.
            </p>
          </div>

          <div className="divide-y divide-slate-200 border-t border-b border-slate-200">
            {samples.length > 0 ? (
              samples.slice(0, 4).map((sample) => {
                const sampleKey = sample.id || sample.url;
                const isRunningThis = isLoading && activeSampleId === sampleKey;
                return (
                  <button
                    key={sampleKey}
                    type="button"
                    disabled={isLoading}
                    onClick={() => handleSelectSample(sample)}
                    className="w-full py-3.5 flex items-start justify-between gap-3 text-left group hover:bg-slate-100/70 -mx-2 px-2 rounded-md transition disabled:opacity-60 cursor-pointer"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <p className="text-sm font-semibold text-slate-800 group-hover:text-slate-950 truncate">
                        {sample.title || sample.name || 'Sample product'}
                      </p>
                      <p className="text-xs text-slate-500 font-mono">
                        {sample.platform || 'E-commerce'}
                        {sample.product_rating ? ` · ${sample.product_rating}★` : ''}
                      </p>
                    </div>
                    {isRunningThis ? (
                      <span className="w-4 h-4 mt-1 border-2 border-slate-600 border-t-transparent rounded-full animate-spin shrink-0" />
                    ) : (
                      <ArrowUpRight className="w-4 h-4 mt-1 text-slate-400 group-hover:text-slate-900 shrink-0 transition" />
                    )}
                  </button>
                );
              })
            ) : (
              <div className="py-4 text-xs text-slate-500 space-y-2">
                <p>No quick listings loaded right now.</p>
                <p>Paste any Amazon India or Flipkart URL on the left to start scanning.</p>
              </div>
            )}
          </div>

          <div className="text-xs text-slate-500 space-y-1.5 pt-1">
            <p className="font-semibold text-slate-700">Report includes</p>
            <p className="leading-relaxed">
              0–100 trust score, genuine vs. flagged review breakdown, duplicate text clusters, and rating-to-text mismatch checks.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
