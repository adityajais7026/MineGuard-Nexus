import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const FRONTEND_ROOT = path.resolve(import.meta.dirname, '..');
const SRC_ROOT = path.join(FRONTEND_ROOT, 'src');
const CACHE_ROOT = path.join(FRONTEND_ROOT, 'node_modules', '.cache');

async function importVirtualModule(sourceCode) {
  await fs.mkdir(CACHE_ROOT, { recursive: true });
  const tmpDir = await fs.mkdtemp(path.join(CACHE_ROOT, 'mg-ai-vision-test-'));
  const outfile = path.join(tmpDir, 'bundle.mjs');
  await build({
    stdin: {
      contents: sourceCode,
      resolveDir: SRC_ROOT,
      loader: 'tsx',
    },
    bundle: true,
    format: 'esm',
    platform: 'node',
    jsx: 'automatic',
    outfile,
    alias: { '@': SRC_ROOT },
    external: ['react', 'react-dom', 'react-router-dom', 'lucide-react', 'axios'],
    define: {
      'import.meta.env.VITE_API_BASE_URL': JSON.stringify('/api/v1'),
    },
  });
  const mod = await import(pathToFileURL(outfile).href);
  return {
    mod,
    cleanup: () => fs.rm(tmpDir, { recursive: true, force: true }),
  };
}

test('validateUploadFile accepts valid JPG/PNG/MP4 and rejects empty, oversized, or unsupported files', async () => {
  const { mod, cleanup } = await importVirtualModule(`
    export * from '@/components/ai/aiMonitoringHelpers';
  `);
  try {
    assert.equal(mod.validateUploadFile({ name: 'mine.jpg', type: 'image/jpeg', size: 1024 }, 25), null);
    assert.equal(mod.validateUploadFile({ name: 'frame.png', type: 'image/png', size: 2048 }, 25), null);
    assert.equal(mod.validateUploadFile({ name: 'clip.mp4', type: 'video/mp4', size: 500_000 }, 25), null);

    assert.match(mod.validateUploadFile(null, 25), /Select a JPG/i);
    assert.match(mod.validateUploadFile({ name: 'empty.jpg', type: 'image/jpeg', size: 0 }, 25), /empty/i);
    assert.match(
      mod.validateUploadFile({ name: 'huge.mp4', type: 'video/mp4', size: 30 * 1024 * 1024 }, 25),
      /exceeds the 25 MB/i,
    );
    assert.match(
      mod.validateUploadFile({ name: 'report.pdf', type: 'application/pdf', size: 1024 }, 25),
      /Unsupported file type/i,
    );
  } finally {
    await cleanup();
  }
});

test('AIInferenceStatusBanner renders loading, model-unavailable, error, no-result, and success states', async () => {
  const { mod, cleanup } = await importVirtualModule(`
    export { AIInferenceStatusBanner } from '@/components/ai/SafetyViolationAnalysisPanel';
  `);
  try {
    const { AIInferenceStatusBanner } = mod;

    // 1. Loading state
    const loadingHtml = renderToStaticMarkup(
      React.createElement(AIInferenceStatusBanner, {
        modelInfo: { model_available: true, model_status: 'ready' },
        isPending: true,
        error: null,
        lastResult: null,
      }),
    );
    assert.match(loadingHtml, /data-ai-status="loading"/);
    assert.match(loadingHtml, /Running AI safety inference/i);

    // 2. Missing model state (never claims inference succeeded)
    const missingHtml = renderToStaticMarkup(
      React.createElement(AIInferenceStatusBanner, {
        modelInfo: {
          model_available: false,
          model_status: 'missing',
          load_error: 'AI model weights file yolov8n.onnx is not provisioned.',
          limitations_notice: 'Provision ONNX model.',
        },
        isPending: false,
        error: null,
        lastResult: null,
      }),
    );
    assert.match(missingHtml, /data-ai-status="model-unavailable"/);
    assert.match(missingHtml, /AI Model Weights Are Not Provisioned/i);
    assert.match(missingHtml, /yolov8n\.onnx/);

    // 3. Failure / error state (no fabricated violation report)
    const errorHtml = renderToStaticMarkup(
      React.createElement(AIInferenceStatusBanner, {
        modelInfo: { model_available: true, model_status: 'ready' },
        isPending: false,
        error: 'Uploaded video could not be decoded for frame inference.',
        lastResult: null,
      }),
    );
    assert.match(errorHtml, /data-ai-status="error"/);
    assert.match(errorHtml, /role="alert"/);
    assert.match(errorHtml, /Uploaded video could not be decoded/i);

    // 4. No-result state (0 detections)
    const noResHtml = renderToStaticMarkup(
      React.createElement(AIInferenceStatusBanner, {
        modelInfo: { model_available: true, model_status: 'ready' },
        isPending: false,
        error: null,
        lastResult: {
          event: {
            id: 'ev-0',
            event_code: 'AI-20261202-00001',
            detections: [],
            violation_analysis: {
              overall_status: 'no_violations_detected',
              summary: 'No violations detected by the model.',
            },
          },
        },
      }),
    );
    assert.match(noResHtml, /data-ai-status="no-results"/);
    assert.match(noResHtml, /No Objects Detected Above Confidence Cutoff/i);
    assert.match(noResHtml, /No violations detected by the model\./);

    // 5. Success state
    const okHtml = renderToStaticMarkup(
      React.createElement(AIInferenceStatusBanner, {
        modelInfo: { model_available: true, model_status: 'ready' },
        isPending: false,
        error: null,
        lastResult: {
          event: {
            id: 'ev-1',
            event_code: 'AI-20261202-00002',
            detections: [{ class_name: 'person', confidence: 0.91, bbox: { x1: 10, y1: 20, x2: 100, y2: 200 } }],
            violation_analysis: {
              overall_status: 'violations_flagged',
              summary: 'Worker appears to be missing a safety helmet. (AI-flagged — pending human verification).',
            },
          },
        },
      }),
    );
    assert.match(okHtml, /data-ai-status="success"/);
    assert.match(okHtml, /AI-20261202-00002/);
    assert.match(okHtml, /1 object detection\(s\) logged/);
  } finally {
    await cleanup();
  }
});

test('SafetyViolationAnalysisPanel renders supported violation, uncertain review, and no-violation states accurately', async () => {
  const { mod, cleanup } = await importVirtualModule(`
    export { SafetyViolationAnalysisPanel } from '@/components/ai/SafetyViolationAnalysisPanel';
  `);
  try {
    const { SafetyViolationAnalysisPanel } = mod;

    // 1. Supported violation finding with all 5 required fields
    const supportedHtml = renderToStaticMarkup(
      React.createElement(SafetyViolationAnalysisPanel, {
        detectionsCount: 2,
        sourceType: 'image_upload',
        analysis: {
          schema_version: '1.0',
          overall_status: 'violations_flagged',
          summary: 'Worker appears to be missing a safety helmet. (AI-flagged — pending human verification).',
          disclaimer: 'All AI-flagged findings require mandatory Safety Officer verification.',
          supported_violation_count: 1,
          manual_review_count: 0,
          detected_object_counts: { person: 1, no_helmet: 1 },
          confidence_threshold_used: 0.35,
          strong_confidence_floor: 0.55,
          frames_sampled: 1,
          findings: [
            {
              id: 'F-01',
              finding_type: 'supported_violation',
              rule_code: 'ppe_missing_helmet',
              incident_category: 'ppe_violation',
              violation: 'Worker appears to be missing a safety helmet.',
              detail: "Matched 'no_helmet' (88.0%) to Worker #1's head region.",
              evidence: {
                frame_index: null,
                person: { class_name: 'person', confidence: 0.93, bbox: { x1: 320, y1: 80, x2: 420, y2: 320 } },
                related_detections: [
                  { class_name: 'no_helmet', confidence: 0.88, bbox: { x1: 340, y1: 80, x2: 400, y2: 130 } },
                ],
                spatial_metric: { zone: 'head', match_score: 0.95 },
              },
              severity: 'high',
              severity_label: 'High',
              recommended_action: 'Verify the frame visually and immediately require a compliant safety helmet.',
              review_status: 'pending_review',
              review_status_label: 'AI-flagged — pending human verification',
              ai_flagged: true,
            },
          ],
        },
      }),
    );

    assert.match(supportedHtml, /Safety Violation Analysis/);
    assert.match(supportedHtml, /Worker appears to be missing a safety helmet\./);
    assert.match(supportedHtml, /Severity: High/);
    assert.match(supportedHtml, /AI-flagged — pending human verification/);
    assert.match(supportedHtml, /person \(93\.0%\) bbox \[320, 80, 420, 320\]/);
    assert.match(supportedHtml, /no_helmet \(88\.0%\) bbox \[340, 80, 400, 130\]/);
    assert.match(supportedHtml, /Recommended action:/);

    // 2. Uncertain / obscured finding
    const uncertainHtml = renderToStaticMarkup(
      React.createElement(SafetyViolationAnalysisPanel, {
        detectionsCount: 1,
        sourceType: 'image_upload',
        analysis: {
          schema_version: '1.0',
          overall_status: 'manual_review_required',
          summary: 'Unable to determine—manual review required.',
          disclaimer: 'A Safety Officer must review the evidence frame manually.',
          supported_violation_count: 0,
          manual_review_count: 1,
          detected_object_counts: { person: 1 },
          confidence_threshold_used: 0.35,
          strong_confidence_floor: 0.55,
          frames_sampled: 1,
          findings: [
            {
              id: 'F-01',
              finding_type: 'uncertain_review',
              rule_code: 'ppe_model_capability_gap',
              incident_category: 'unsafe_working_conditions',
              violation: 'Unable to determine—manual review required.',
              detail: 'Active model does not classify helmets or vests.',
              evidence: {
                frame_index: null,
                person: null,
                related_detections: [
                  { class_name: 'person', confidence: 0.89, bbox: { x1: 50, y1: 60, x2: 150, y2: 280 } },
                ],
              },
              severity: 'needs_review',
              severity_label: 'Needs review',
              recommended_action: 'Review the annotated frame manually to verify PPE compliance.',
              review_status: 'pending_review',
              review_status_label: 'AI-flagged — pending human verification',
              ai_flagged: true,
            },
          ],
        },
      }),
    );

    assert.match(uncertainHtml, /data-analysis-status="manual_review_required"/);
    assert.match(uncertainHtml, /Unable to determine—manual review required\./);
    assert.match(uncertainHtml, /Needs human review/);
    assert.match(uncertainHtml, /Severity: Needs review/);

    // 3. No violations detected (explicitly avoids claiming scene is completely safe)
    const noViolationHtml = renderToStaticMarkup(
      React.createElement(SafetyViolationAnalysisPanel, {
        detectionsCount: 0,
        sourceType: 'image_upload',
        analysis: {
          schema_version: '1.0',
          overall_status: 'no_violations_detected',
          summary: 'No violations detected by the model.',
          disclaimer:
            'Automated analysis did not identify supported safety violations above the active confidence threshold. This does not certify that the scene is completely safe; operational supervision still applies.',
          supported_violation_count: 0,
          manual_review_count: 0,
          detected_object_counts: {},
          confidence_threshold_used: 0.35,
          strong_confidence_floor: 0.55,
          frames_sampled: 1,
          findings: [],
        },
      }),
    );

    assert.match(noViolationHtml, /data-analysis-status="no_violations_detected"/);
    assert.match(noViolationHtml, /No violations detected by the model\./);
    assert.match(noViolationHtml, /does not certify that the scene is completely safe/i);
  } finally {
    await cleanup();
  }
});

test('RequiredPpeRulesSelector allows only supported PPE classes and clearly disables unsupported categories', async () => {
  const { mod, cleanup } = await importVirtualModule(`
    export { RequiredPpeRulesSelector, SafetyViolationAnalysisPanel } from '@/components/ai/SafetyViolationAnalysisPanel';
    export { extractErrorMessage } from '@/api/client';
  `);
  try {
    const { RequiredPpeRulesSelector, SafetyViolationAnalysisPanel, extractErrorMessage } = mod;
    const html = renderToStaticMarkup(
      React.createElement(RequiredPpeRulesSelector, {
        categories: [
          { key: 'helmet', label: 'Safety Helmet / Hardhat', supported: true, positive_supported: true, negative_supported: true, default_required: true },
          { key: 'vest', label: 'High-Visibility Safety Vest', supported: true, positive_supported: true, negative_supported: true, default_required: true },
          { key: 'mask', label: 'Respiratory Mask / Respirator', supported: true, positive_supported: true, negative_supported: true, default_required: false, optional_by_default: true },
          { key: 'gloves', label: 'Protective Safety Gloves', supported: false, positive_supported: false, negative_supported: false, default_required: false, unsupported_reason: 'Not detected by active model (ppe-yolo26s.onnx)' },
          { key: 'boots', label: 'Safety Boots / Safety Shoes', supported: false, positive_supported: false, negative_supported: false, default_required: false, unsupported_reason: 'Not detected by active model (ppe-yolo26s.onnx)' },
        ],
        selected: ['helmet', 'vest'],
        onToggle: () => {},
      }),
    );

    assert.match(html, /data-ppe-category="helmet" data-ppe-supported="true"/);
    assert.match(html, /data-ppe-category="mask" data-ppe-supported="true"/);
    assert.match(html, /Optional/);
    assert.match(html, /data-ppe-category="gloves" data-ppe-supported="false"/);
    assert.match(html, /data-ppe-category="boots" data-ppe-supported="false"/);
    assert.match(html, /Unsupported/);

    // Panel renders evaluated rules, optional skipped categories, and unsupported categories transparently
    const scopeHtml = renderToStaticMarkup(
      React.createElement(SafetyViolationAnalysisPanel, {
        detectionsCount: 3,
        sourceType: 'image_upload',
        analysis: {
          schema_version: '1.0',
          overall_status: 'no_violations_detected',
          summary: 'No violations detected by the model.',
          disclaimer: 'Does not certify the scene is completely safe.',
          supported_violation_count: 0,
          manual_review_count: 0,
          detected_object_counts: { Person: 1, Hardhat: 1, 'Safety Vest': 1 },
          confidence_threshold_used: 0.35,
          strong_confidence_floor: 0.55,
          frames_sampled: 1,
          required_ppe_evaluated: ['helmet', 'vest'],
          optional_ppe_not_required: ['mask'],
          unsupported_ppe_categories: ['gloves', 'boots', 'goggles'],
          findings: [],
        },
      }),
    );
    assert.match(scopeHtml, /data-analysis-ppe-scope="true"/);
    assert.match(scopeHtml, /Safety Helmet \/ Hardhat, High-Visibility Safety Vest/);
    assert.match(scopeHtml, /Optional \(not required\): Respiratory Mask \/ Respirator/);
    assert.match(scopeHtml, /Not detected by model:/);
    assert.match(scopeHtml, /Protective Safety Gloves/);

    // Timeout Axios error produces clear user-facing timeout message
    const timeoutErr = { isAxiosError: true, code: 'ECONNABORTED', message: 'timeout of 60000ms exceeded' };
    assert.match(extractErrorMessage(timeoutErr), /timed out/i);
  } finally {
    await cleanup();
  }
});
