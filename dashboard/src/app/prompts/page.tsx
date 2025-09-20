"use client";

import { useState, useEffect } from "react";
import { useSession } from "next-auth/react";
import dynamic from 'next/dynamic';

// Dynamically import Monaco Editor to avoid SSR issues
const MonacoEditor = dynamic(() => import('@monaco-editor/react'), { 
  ssr: false,
  loading: () => <div className="w-full h-96 bg-gray-50 animate-pulse rounded border"></div>
});

// Helper functions for flattening/unflattening nested objects
function flattenObject(obj: any, prefix = ''): Record<string, any> {
  const flattened: Record<string, any> = {};
  
  for (const key in obj) {
    if (obj[key] !== null && typeof obj[key] === 'object' && !Array.isArray(obj[key])) {
      Object.assign(flattened, flattenObject(obj[key], `${prefix}${key}.`));
    } else {
      flattened[`${prefix}${key}`] = obj[key];
    }
  }
  
  return flattened;
}

function unflattenObject(flattened: Record<string, any>): any {
  const result: any = {};
  
  for (const key in flattened) {
    const keys = key.split('.');
    let current = result;
    
    for (let i = 0; i < keys.length - 1; i++) {
      if (!(keys[i] in current)) {
        current[keys[i]] = {};
      }
      current = current[keys[i]];
    }
    
    current[keys[keys.length - 1]] = flattened[key];
  }
  
  return result;
}

export default function PromptsPage() {
  const { data: session } = useSession();
  const [activeTab, setActiveTab] = useState<'schema' | 'prompt' | 'example'>('schema');
  const [schema, setSchema] = useState('');
  const [prompt, setPrompt] = useState('');
  const [example, setExample] = useState('');
  const [exampleForm, setExampleForm] = useState<Record<string, any>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  useEffect(() => {
    loadCurrentConfig();
  }, []);

  const loadCurrentConfig = async () => {
    try {
      setLoading(true);
      const [schemaRes, promptRes, exampleRes] = await Promise.all([
        fetch('/api/schema'),
        fetch('/api/prompts'),
        fetch('/api/examples')
      ]);
      
      if (schemaRes.ok) {
        const schemaData = await schemaRes.json();
        setSchema(JSON.stringify(schemaData, null, 2));
      }
      
      if (promptRes.ok) {
        const promptData = await promptRes.json();
        setPrompt(promptData.prompt || '');
      }
      
      if (exampleRes.ok) {
        const exampleData = await exampleRes.json();
        setExample(JSON.stringify(exampleData.example, null, 2));
        setExampleForm(exampleData.example);
      }
    } catch (err) {
      console.error('Failed to load config:', err);
      setMessage({ type: 'error', text: 'Failed to load current configuration' });
    } finally {
      setLoading(false);
    }
  };

  const validateJSON = (jsonString: string): boolean => {
    try {
      JSON.parse(jsonString);
      return true;
    } catch {
      return false;
    }
  };

  const saveConfig = async () => {
    try {
      setSaving(true);
      setMessage(null);

      if (activeTab === 'schema') {
        // Validate JSON schema
        if (!validateJSON(schema)) {
          throw new Error('Invalid JSON schema format');
        }
        JSON.parse(schema);
        
        const response = await fetch('/api/schema', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ schema: JSON.parse(schema) })
        });
        
        if (!response.ok) {
          throw new Error('Failed to save schema');
        }
        
        setMessage({ type: 'success', text: 'Schema saved successfully' });
      } else if (activeTab === 'prompt') {
        const response = await fetch('/api/prompts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prompt })
        });
        
        if (!response.ok) {
          throw new Error('Failed to save prompt');
        }
        
        setMessage({ type: 'success', text: 'Prompt saved successfully' });
      } else if (activeTab === 'example') {
        const response = await fetch('/api/examples', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ example: exampleForm })
        });
        
        if (!response.ok) {
          throw new Error('Failed to save example');
        }
        
        setMessage({ type: 'success', text: 'Example saved successfully' });
      }
    } catch (err) {
      console.error('Save error:', err);
      setMessage({ 
        type: 'error', 
        text: err instanceof Error ? err.message : 'Failed to save configuration' 
      });
    } finally {
      setSaving(false);
    }
  };

  const resetToDefault = async () => {
    if (!confirm('Reset to default configuration? This will overwrite your changes.')) {
      return;
    }

    try {
      const response = await fetch(`/api/${activeTab}`, { method: 'DELETE' });
      if (response.ok) {
        await loadCurrentConfig();
        setMessage({ type: 'success', text: 'Reset to default successfully' });
      }
    } catch (err) {
      setMessage({ type: 'error', text: 'Failed to reset to default' });
    }
  };

  if (!session) {
    return (
      <div className="max-w-7xl mx-auto p-6">
        <div className="text-center py-12">
          <p className="text-gray-500">Please sign in to access prompt configuration.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto p-6">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-[var(--foreground)]">Prompt Configuration</h1>
        <p className="text-[var(--muted-foreground)] mt-1">
          Customize the schema and prompts used for call analytics
        </p>
      </div>

      {/* Tab Navigation */}
      <div className="border-b border-[var(--border)] mb-6">
        <nav className="flex space-x-8">
          <button
            onClick={() => setActiveTab('schema')}
            className={`py-2 px-1 border-b-2 font-medium text-sm transition-colors ${
              activeTab === 'schema'
                ? 'border-[var(--primary)] text-[var(--primary)]'
                : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-gray-300'
            }`}
          >
            JSON Schema
          </button>
          <button
            onClick={() => setActiveTab('prompt')}
            className={`py-2 px-1 border-b-2 font-medium text-sm transition-colors ${
              activeTab === 'prompt'
                ? 'border-[var(--primary)] text-[var(--primary)]'
                : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-gray-300'
            }`}
          >
            System Prompt
          </button>
          <button
            onClick={() => setActiveTab('example')}
            className={`py-2 px-1 border-b-2 font-medium text-sm transition-colors ${
              activeTab === 'example'
                ? 'border-[var(--primary)] text-[var(--primary)]'
                : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-gray-300'
            }`}
          >
            Example JSON
          </button>
        </nav>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-[var(--primary)]"></div>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Editor */}
          <div className="bg-[var(--card)] border border-[var(--border)] rounded-lg p-4">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-medium text-[var(--foreground)]">
                {activeTab === 'schema' ? 'PostCallAnalytics JSON Schema' : 'System Prompt Template'}
              </h3>
              <div className="flex gap-2">
                <button
                  onClick={resetToDefault}
                  className="px-4 py-2 text-sm border rounded-lg font-medium transition-colors"
                >
                  Reset to Default
                </button>
                <button
                  onClick={saveConfig}
                  disabled={saving}
                  className="px-4 py-2 text-sm border rounded-lg font-medium transition-colors"
                >
                  {saving ? 'Saving...' : 'Save'}
                </button>
              </div>
            </div>

            {activeTab === 'example' ? (
              <div className="space-y-4 max-h-96 overflow-y-auto">
                {/* Classification Card */}
                {exampleForm.classification && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">Classification</h4>
                      <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">object</span>
                    </div>
                    <div className="space-y-3">
                      {/* automation_type */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">automation_type</label>
                        <select
                          value={exampleForm.classification.automation_type || 'Automated'}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            classification: { ...prev.classification, automation_type: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="Automated">Automated</option>
                          <option value="Escalated">Escalated</option>
                        </select>
                      </div>
                      
                      {/* resolution_status */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">resolution_status</label>
                        <select
                          value={exampleForm.classification.resolution_status || 'Successful'}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            classification: { ...prev.classification, resolution_status: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="Successful">Successful</option>
                          <option value="Partially Successful">Partially Successful</option>
                          <option value="Unsuccessful">Unsuccessful</option>
                        </select>
                      </div>
                      
                      {/* intent */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">intent</label>
                        <input
                          type="text"
                          value={exampleForm.classification.intent || ''}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            classification: { ...prev.classification, intent: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                          placeholder="e.g., Order Status"
                        />
                      </div>
                      
                      {/* escalate_reason */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">escalate_reason</label>
                        <input
                          type="text"
                          value={exampleForm.classification.escalate_reason || ''}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            classification: { ...prev.classification, escalate_reason: e.target.value || null }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                          placeholder="Optional escalation reason"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {/* QA Scores Card */}
                {exampleForm.qa_scores && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">QA Scores</h4>
                      <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">object</span>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      {Object.entries(exampleForm.qa_scores).map(([scoreKey, scoreValue]) => (
                        <div key={scoreKey} className="space-y-1">
                          <label className="text-sm font-medium">{scoreKey.replace('_', ' ')}</label>
                          <input
                            type="number"
                            min="0"
                            max="1"
                            step="0.1"
                            value={String(scoreValue ?? 0)}
                            onChange={(e) => setExampleForm(prev => ({
                              ...prev,
                              qa_scores: { ...prev.qa_scores, [scoreKey]: parseFloat(e.target.value) || 0 }
                            }))}
                            className="w-full p-2 border border-gray-300 rounded text-sm"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Categories Card */}
                {exampleForm.categories && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">Categories</h4>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">array</span>
                        <button
                          onClick={() => {
                            setExampleForm(prev => ({
                              ...prev,
                              categories: [...(prev.categories || []), { label: 'New Category', confidence: 1.0 }]
                            }));
                          }}
                          className="px-2 py-1 text-xs border border-gray-300 rounded hover:bg-gray-50 transition-colors"
                        >
                          + Add
                        </button>
                      </div>
                    </div>
                    
                    <div className="space-y-3">
                      {(exampleForm.categories as any[]).map((category, index) => (
                        <div key={index} className="border border-gray-200 rounded p-3 bg-gray-50">
                          <div className="grid grid-cols-12 gap-3 items-center">
                            <div className="col-span-2">
                              <label className="text-xs font-medium text-gray-600">Label</label>
                            </div>
                            <div className="col-span-4">
                              <input
                                type="text"
                                value={category.label || ''}
                                onChange={(e) => {
                                  const newCategories = [...(exampleForm.categories as any[])];
                                  newCategories[index] = { ...category, label: e.target.value };
                                  setExampleForm(prev => ({ ...prev, categories: newCategories }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm"
                                placeholder="Category label"
                              />
                            </div>
                            <div className="col-span-2">
                              <label className="text-xs font-medium text-gray-600">Confidence</label>
                            </div>
                            <div className="col-span-3">
                              <input
                                type="number"
                                min="0"
                                max="1"
                                step="0.1"
                                value={category.confidence || 1.0}
                                onChange={(e) => {
                                  const newCategories = [...(exampleForm.categories as any[])];
                                  newCategories[index] = { ...category, confidence: parseFloat(e.target.value) || 0 };
                                  setExampleForm(prev => ({ ...prev, categories: newCategories }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm"
                              />
                            </div>
                            <div className="col-span-1">
                              <button
                                onClick={() => {
                                  const newCategories = (exampleForm.categories as any[]).filter((_, i) => i !== index);
                                  setExampleForm(prev => ({ ...prev, categories: newCategories }));
                                }}
                                className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors"
                              >
                                ×
                              </button>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Citations Card */}
                {exampleForm.citations && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">Citations</h4>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">array</span>
                        <button
                          onClick={() => {
                            setExampleForm(prev => ({
                              ...prev,
                              citations: [...(prev.citations || []), { type: 'reference', turn_indices: [0], rationale: 'New citation' }]
                            }));
                          }}
                          className="px-2 py-1 text-xs border border-gray-300 rounded hover:bg-gray-50 transition-colors"
                        >
                          + Add
                        </button>
                        <button
                          onClick={() => {
                            setExampleForm(prev => {
                              const { citations, ...rest } = prev;
                              return rest;
                            });
                          }}
                          className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors"
                        >
                          Delete Card
                        </button>
                      </div>
                    </div>
                    
                    <div className="space-y-3">
                      {(exampleForm.citations as any[]).map((citation, index) => (
                        <div key={index} className="border border-gray-200 rounded p-3 bg-gray-50">
                          <div className="grid grid-cols-12 gap-3 items-start">
                            <div className="col-span-2">
                              <label className="text-xs font-medium text-gray-600">Type</label>
                              <input
                                type="text"
                                value={citation.type || ''}
                                onChange={(e) => {
                                  const newCitations = [...(exampleForm.citations as any[])];
                                  newCitations[index] = { ...citation, type: e.target.value };
                                  setExampleForm(prev => ({ ...prev, citations: newCitations }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                                placeholder="e.g., guidance"
                              />
                            </div>
                            <div className="col-span-3">
                              <label className="text-xs font-medium text-gray-600">Turn Indices</label>
                              <input
                                type="text"
                                value={Array.isArray(citation.turn_indices) ? citation.turn_indices.join(', ') : ''}
                                onChange={(e) => {
                                  const indices = e.target.value.split(',').map(n => parseInt(n.trim())).filter(n => !isNaN(n));
                                  const newCitations = [...(exampleForm.citations as any[])];
                                  newCitations[index] = { ...citation, turn_indices: indices };
                                  setExampleForm(prev => ({ ...prev, citations: newCitations }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                                placeholder="e.g., 2, 4"
                              />
                            </div>
                            <div className="col-span-6">
                              <label className="text-xs font-medium text-gray-600">Rationale</label>
                              <input
                                type="text"
                                value={citation.rationale || ''}
                                onChange={(e) => {
                                  const newCitations = [...(exampleForm.citations as any[])];
                                  newCitations[index] = { ...citation, rationale: e.target.value };
                                  setExampleForm(prev => ({ ...prev, citations: newCitations }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                                placeholder="Explanation of citation"
                              />
                            </div>
                            <div className="col-span-1">
                              <button
                                onClick={() => {
                                  const newCitations = (exampleForm.citations as any[]).filter((_, i) => i !== index);
                                  setExampleForm(prev => ({ ...prev, citations: newCitations }));
                                }}
                                className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors mt-5"
                              >
                                ×
                              </button>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Red Flags Card */}
                {exampleForm.red_flags && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">Red Flags</h4>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">array</span>
                        <button
                          onClick={() => {
                            setExampleForm(prev => ({
                              ...prev,
                              red_flags: [...(prev.red_flags || []), { category: 'general', message: 'New red flag', severity: 'medium' }]
                            }));
                          }}
                          className="px-2 py-1 text-xs border border-gray-300 rounded hover:bg-gray-50 transition-colors"
                        >
                          + Add
                        </button>
                        <button
                          onClick={() => {
                            setExampleForm(prev => {
                              const { red_flags, ...rest } = prev;
                              return rest;
                            });
                          }}
                          className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors"
                        >
                          Delete Card
                        </button>
                      </div>
                    </div>
                    
                    <div className="space-y-3">
                      {(exampleForm.red_flags as any[]).map((flag, index) => (
                        <div key={index} className="border border-gray-200 rounded p-3 bg-gray-50">
                          <div className="grid grid-cols-12 gap-3 items-start">
                            <div className="col-span-3">
                              <label className="text-xs font-medium text-gray-600">Category</label>
                              <input
                                type="text"
                                value={flag.category || ''}
                                onChange={(e) => {
                                  const newFlags = [...(exampleForm.red_flags as any[])];
                                  newFlags[index] = { ...flag, category: e.target.value };
                                  setExampleForm(prev => ({ ...prev, red_flags: newFlags }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                                placeholder="e.g., service_quality"
                              />
                            </div>
                            <div className="col-span-2">
                              <label className="text-xs font-medium text-gray-600">Severity</label>
                              <select
                                value={flag.severity || 'medium'}
                                onChange={(e) => {
                                  const newFlags = [...(exampleForm.red_flags as any[])];
                                  newFlags[index] = { ...flag, severity: e.target.value };
                                  setExampleForm(prev => ({ ...prev, red_flags: newFlags }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                              >
                                <option value="low">low</option>
                                <option value="medium">medium</option>
                                <option value="high">high</option>
                              </select>
                            </div>
                            <div className="col-span-6">
                              <label className="text-xs font-medium text-gray-600">Message</label>
                              <input
                                type="text"
                                value={flag.message || ''}
                                onChange={(e) => {
                                  const newFlags = [...(exampleForm.red_flags as any[])];
                                  newFlags[index] = { ...flag, message: e.target.value };
                                  setExampleForm(prev => ({ ...prev, red_flags: newFlags }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm mt-1"
                                placeholder="Description of the red flag"
                              />
                            </div>
                            <div className="col-span-1">
                              <button
                                onClick={() => {
                                  const newFlags = (exampleForm.red_flags as any[]).filter((_, i) => i !== index);
                                  setExampleForm(prev => ({ ...prev, red_flags: newFlags }));
                                }}
                                className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors mt-5"
                              >
                                ×
                              </button>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Customer Sentiment Card */}
                {exampleForm.customer_sentiment && (
                  <div className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">Customer Sentiment</h4>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">object</span>
                        <button
                          onClick={() => {
                            setExampleForm(prev => {
                              const { customer_sentiment, ...rest } = prev;
                              return rest;
                            });
                          }}
                          className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors"
                        >
                          Delete Card
                        </button>
                      </div>
                    </div>
                    <div className="space-y-3">
                      {/* start */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">start</label>
                        <select
                          value={exampleForm.customer_sentiment.start || 'Neutral'}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            customer_sentiment: { ...prev.customer_sentiment, start: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="Negative">Negative</option>
                          <option value="Neutral">Neutral</option>
                          <option value="Positive">Positive</option>
                        </select>
                      </div>
                      
                      {/* end */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">end</label>
                        <select
                          value={exampleForm.customer_sentiment.end || 'Neutral'}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            customer_sentiment: { ...prev.customer_sentiment, end: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="Negative">Negative</option>
                          <option value="Neutral">Neutral</option>
                          <option value="Positive">Positive</option>
                        </select>
                      </div>
                      
                      {/* trend */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">trend</label>
                        <select
                          value={exampleForm.customer_sentiment.trend || 'flat'}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            customer_sentiment: { ...prev.customer_sentiment, trend: e.target.value }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                        >
                          <option value="up">up</option>
                          <option value="down">down</option>
                          <option value="flat">flat</option>
                        </select>
                      </div>
                      
                      {/* delta */}
                      <div className="grid grid-cols-3 gap-3 items-center">
                        <label className="text-sm font-medium">delta</label>
                        <input
                          type="number"
                          min="-1"
                          max="1"
                          step="0.1"
                          value={exampleForm.customer_sentiment.delta || 0}
                          onChange={(e) => setExampleForm(prev => ({
                            ...prev,
                            customer_sentiment: { ...prev.customer_sentiment, delta: parseFloat(e.target.value) || 0 }
                          }))}
                          className="col-span-2 p-2 border border-gray-300 rounded text-sm"
                          placeholder="e.g., 0.3"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {/* Array fields with add/remove */}
                {Object.entries(exampleForm).filter(([key]) => 
                  !['classification', 'qa_scores', 'customer_sentiment'].includes(key) && Array.isArray(exampleForm[key])
                ).map(([key, value]) => (
                  <div key={key} className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-medium text-gray-900">{key}</h4>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">array</span>
                        <button
                          onClick={() => {
                            const newItem = key === 'next_actions' ? 'New action item' 
                              : key === 'categories' ? { label: 'New Category', confidence: 1.0 }
                              : key === 'citations' ? { type: 'reference', turn_indices: [], rationale: 'New citation' }
                              : key === 'red_flags' ? { category: 'general', message: 'New red flag', severity: 'medium' }
                              : key === 'sanitized_turns' ? { idx: 0, speaker: 'AGENT', text: 'New turn', timestamp_ms: null }
                              : 'New item';
                            
                            setExampleForm(prev => ({
                              ...prev,
                              [key]: [...(prev[key] || []), newItem]
                            }));
                          }}
                          className="px-2 py-1 text-xs border border-gray-300 rounded hover:bg-gray-50 transition-colors"
                        >
                          + Add
                        </button>
                      </div>
                    </div>
                    
                    <div className="space-y-2">
                      {(value as any[]).map((item, index) => (
                        <div key={index} className="flex items-center gap-2 p-2 bg-gray-50 rounded border">
                          <div className="flex-1">
                            {typeof item === 'string' ? (
                              <input
                                type="text"
                                value={item}
                                onChange={(e) => {
                                  const newArray = [...(value as any[])];
                                  newArray[index] = e.target.value;
                                  setExampleForm(prev => ({ ...prev, [key]: newArray }));
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm"
                              />
                            ) : (
                              <textarea
                                value={JSON.stringify(item, null, 2)}
                                onChange={(e) => {
                                  try {
                                    const parsed = JSON.parse(e.target.value);
                                    const newArray = [...(value as any[])];
                                    newArray[index] = parsed;
                                    setExampleForm(prev => ({ ...prev, [key]: newArray }));
                                  } catch {
                                    // Keep typing
                                  }
                                }}
                                className="w-full p-2 border border-gray-300 rounded text-sm font-mono"
                                rows={2}
                              />
                            )}
                          </div>
                          <button
                            onClick={() => {
                              const newArray = (value as any[]).filter((_, i) => i !== index);
                              setExampleForm(prev => ({ ...prev, [key]: newArray }));
                            }}
                            className="px-2 py-1 text-xs text-red-600 border border-red-300 rounded hover:bg-red-50 transition-colors"
                          >
                            Remove
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}

                {/* Other non-array fields */}
                {Object.entries(exampleForm).filter(([key]) => 
                  !['classification', 'qa_scores', 'customer_sentiment'].includes(key) && !Array.isArray(exampleForm[key])
                ).map(([key, value]) => (
                  <div key={key} className="bg-white border border-gray-200 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-3">
                      <h4 className="font-medium text-gray-900">{key}</h4>
                      <span className="text-xs text-gray-500 bg-gray-100 px-2 py-1 rounded">
                        {typeof value}
                      </span>
                    </div>
                    
                    {typeof value === 'object' && value !== null ? (
                      <textarea
                        value={JSON.stringify(value, null, 2)}
                        onChange={(e) => {
                          try {
                            const parsed = JSON.parse(e.target.value);
                            setExampleForm(prev => ({ ...prev, [key]: parsed }));
                          } catch {
                            // Keep typing, don't update until valid JSON
                          }
                        }}
                        className="w-full p-3 border border-gray-300 rounded-md text-sm font-mono bg-gray-50 focus:bg-white focus:border-blue-500 transition-colors"
                        rows={5}
                        placeholder="Enter JSON object..."
                      />
                    ) : (
                      <input
                        type={typeof value === 'number' ? 'number' : 'text'}
                        value={value?.toString() || ''}
                        onChange={(e) => {
                          const newValue = typeof value === 'number' ? parseFloat(e.target.value) || 0 : e.target.value;
                          setExampleForm(prev => ({ ...prev, [key]: newValue }));
                        }}
                        className="w-full p-3 border border-gray-300 rounded-md text-sm bg-gray-50 focus:bg-white focus:border-blue-500 transition-colors"
                        placeholder={`Enter ${typeof value}...`}
                      />
                    )}
                  </div>
                ))}
              </div>
            ) : activeTab === 'schema' ? (
              <div>
                <MonacoEditor
                  height="400px"
                  language="json"
                  value={schema}
                  onChange={(value) => setSchema(value || '')}
                  options={{
                    minimap: { enabled: false },
                    fontSize: 14,
                    lineNumbers: 'on',
                    roundedSelection: false,
                    scrollBeyondLastLine: false,
                    automaticLayout: true,
                    formatOnPaste: true,
                    formatOnType: true
                  }}
                />
                {/* Fallback textarea if Monaco fails to load */}
                {!schema && (
                  <textarea
                    value={schema}
                    onChange={(e) => setSchema(e.target.value)}
                    className="w-full h-96 p-3 border border-[var(--border)] rounded font-mono text-sm resize-none focus:outline-none focus:ring-2 focus:ring-[var(--primary)] focus:border-transparent mt-4"
                    placeholder="Loading schema... If this persists, the JSON schema will appear here"
                  />
                )}
              </div>
            ) : (
              <textarea
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                className="w-full h-96 p-3 border border-[var(--border)] rounded font-mono text-sm resize-none focus:outline-none focus:ring-2 focus:ring-[var(--primary)] focus:border-transparent"
                placeholder="Enter system prompt template..."
              />
            )}
          </div>

          {/* Help Text */}
          <div className="bg-[var(--accent)] border border-[var(--border)] rounded-lg p-4">
            <h4 className="font-medium text-[var(--foreground)] mb-2">
              {activeTab === 'schema' ? 'Schema Editor Help' : activeTab === 'prompt' ? 'Prompt Editor Help' : 'Example JSON Help'}
            </h4>
            <div className="text-sm text-[var(--muted-foreground)] space-y-1">
              {activeTab === 'schema' ? (
                <>
                  <p>• Modify the JSON Schema that defines the structure of call analytics</p>
                  <p>• Add custom fields, change validation rules, or update field types</p>
                  <p>• Schema changes will automatically update the LLM prompt instructions</p>
                  <p>• Use valid JSON Schema draft 2020-12 format</p>
                </>
              ) : activeTab === 'prompt' ? (
                <>
                  <p>• Customize the system prompt sent to the LLM for call analysis</p>
                  <p>• Use {`{brand}`} placeholder for dynamic brand insertion</p>
                  <p>• Include specific instructions for your use case</p>
                  <p>• Prompt will be combined with schema instructions automatically</p>
                </>
              ) : (
                <>
                  <p>• Edit the example JSON shown to the LLM as a reference format</p>
                  <p>• Use key-value form above to modify individual fields easily</p>
                  <p>• Set realistic default values that guide LLM responses</p>
                  <p>• Changes affect the example included in all future prompts</p>
                </>
              )}
            </div>
          </div>

          {/* Status Message */}
          {message && (
            <div className={`p-3 rounded-lg border ${
              message.type === 'success' 
                ? 'bg-green-50 border-green-200 text-green-700'
                : 'bg-red-50 border-red-200 text-red-700'
            }`}>
              {message.text}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
