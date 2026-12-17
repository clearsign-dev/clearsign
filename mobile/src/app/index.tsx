import { Ionicons } from '@expo/vector-icons';
import * as Clipboard from 'expo-clipboard';
import { pickJsonFile } from '../core/importFile';
import { checkText, MAX_RECORD_BYTES } from '../core/reviewPayload';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  type ScrollViewInstance,
  useWindowDimensions,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { BrandHeader } from '../components/BrandHeader';
import { ReviewResult } from '../components/ReviewResult';
import { engineAvailable, reviewSafeJson, type ReviewResponse } from '../core/review';
import { useColors } from '../theme';

const bybitFixture = require('../../assets/fixtures/bybit-safe-tx.json');


export default function ReviewScreen() {
  const colors = useColors();
  const { width, fontScale } = useWindowDimensions();
  const wide = width >= 860 && fontScale <= 1.3;
  const stacked = width < 375 || fontScale > 1.25;
  const scroll = useRef<ScrollViewInstance>(null);
  const requestGeneration = useRef(0);
  const [jsonText, setJsonText] = useState('');
  const [chainId, setChainId] = useState('1');
  const [version, setVersion] = useState(0);
  const resultOffset = useRef(0);
  const workspaceOffset = useRef(0);
  const [result, setResult] = useState<ReviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);

  const clear = () => {
    invalidateReview();
    setJsonText('');
    setVersion(0);
    setChainId('1');
    Keyboard.dismiss();
    scroll.current?.scrollTo({ y: 0, animated: false });
  };

  const invalidateReview = () => {
    requestGeneration.current += 1;
    setWorking(false);
    setResult(null);
    setError(null);
  };

  const replaceInput = (text: string) => {
    invalidateReview();
    try {
      checkText(text, MAX_RECORD_BYTES);
      setJsonText(text);
    } catch (caught) {
      setJsonText('');
      setError(caught instanceof Error ? caught.message : 'Cannot read this transaction.');
    }
  };

  const load = async (source: 'file' | 'clipboard') => {
    invalidateReview();
    const generation = requestGeneration.current;
    setWorking(true);
    try {
      const next = source === 'file' ? await pickJsonFile(MAX_RECORD_BYTES) : await Clipboard.getStringAsync();
      if (requestGeneration.current === generation && next !== null) replaceInput(next);
    } catch {
      if (requestGeneration.current === generation) {
        setJsonText('');
        setError('Import failed. Use valid UTF-8 JSON up to 1 MiB. Check temporary file permissions.');
      }
    } finally {
      if (requestGeneration.current === generation) setWorking(false);
    }
  };

  const review = async () => {
    Keyboard.dismiss();
    const request = requestGeneration.current + 1;
    requestGeneration.current = request;
    setWorking(true);
    setError(null);
    setResult(null);
    try {
      const response = await reviewSafeJson(jsonText, chainId.trim(), version);
      if (requestGeneration.current !== request) return;
      setResult(response);
      if (!wide) requestAnimationFrame(() => {
        if (requestGeneration.current === request) {
          scroll.current?.scrollTo({ y: resultOffset.current + workspaceOffset.current, animated: false });
        }
      });
    } catch (caught) {
      if (requestGeneration.current !== request) return;
      setError(caught instanceof Error ? caught.message : 'The review could not be completed.');
    } finally {
      if (requestGeneration.current === request) setWorking(false);
    }
  };

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: colors.paper }]} edges={['top', 'left', 'right']}>
      <KeyboardAvoidingView style={styles.safe} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={scroll} contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
          <View style={styles.maxWidth}>
            <BrandHeader />
            <View style={[styles.localStrip, { backgroundColor: colors.surface, borderColor: colors.line }]}>
              <View style={[styles.localDot, { backgroundColor: engineAvailable ? colors.clear : colors.warning }]} />
              <Text style={[styles.localText, { color: colors.inkSoft }]}>
                {engineAvailable
                  ? 'Rust engine loaded. Reviews stay on this device.'
                  : 'Native engine unavailable in this preview build.'}
              </Text>
            </View>

            <View onLayout={event => { workspaceOffset.current = event.nativeEvent.layout.y; }}
              style={[styles.workspace, wide && styles.workspaceWide]}>
              <View style={[styles.inputPanel, wide && styles.inputPanelWide, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                <View style={[styles.panelHeading, stacked && styles.stack]}>
                  <View>
                    <Text style={[styles.kicker, { color: colors.inkFaint }]}>SAFE TRANSACTION</Text>
                    <Text style={[styles.heading, { color: colors.ink }]}>Review the signed fields</Text>
                  </View>
                  <Pressable
                    accessibilityLabel="Load attack example"
                    onPress={() => replaceInput(JSON.stringify(bybitFixture, null, 2))}
                    accessibilityRole="button"
                    style={styles.exampleButton}
                  >
                    <Ionicons name="flask-outline" size={16} color={colors.accent} />
                    <Text style={[styles.exampleText, { color: colors.accent }]}>Example</Text>
                  </Pressable>
                </View>

                <Text style={[styles.helper, { color: colors.inkSoft }]}>Paste the JSON you received from Safe, or import the saved record.</Text>
                <View style={[styles.toolRow, stacked && styles.stack]}>
                  <Pressable accessibilityRole="button" onPress={() => load('clipboard')} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Ionicons name="clipboard-outline" size={17} color={colors.ink} />
                    <Text style={[styles.toolText, { color: colors.ink }]}>Paste</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button" onPress={() => load('file')} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Ionicons name="document-outline" size={17} color={colors.ink} />
                    <Text style={[styles.toolText, { color: colors.ink }]}>Import file</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button" accessibilityLabel="Clear transaction" onPress={clear} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Text style={[styles.toolText, { color: colors.ink }]}>Clear</Text>
                  </Pressable>
                </View>
                <TextInput
                  accessibilityLabel="Safe transaction JSON"
                  autoCapitalize="none"
                  autoCorrect={false}
                  multiline
                  onChangeText={replaceInput}
                  placeholder="Paste Safe transaction JSON"
                  placeholderTextColor={colors.inkFaint}
                  spellCheck={false}
                  style={[styles.editor, { backgroundColor: colors.surfaceMuted, borderColor: colors.line, color: colors.ink }]}
                  textAlignVertical="top"
                  value={jsonText}
                />

                <View style={[styles.fieldsRow, stacked && styles.stack]}>
                  <View style={!stacked && styles.chainField}>
                    <Text style={[styles.fieldLabel, { color: colors.inkSoft }]}>Chain ID</Text>
                    <TextInput
                      accessibilityLabel="Chain ID"
                      keyboardType="number-pad"
                      onChangeText={(value) => { invalidateReview(); setChainId(value); }}
                      style={[styles.smallInput, { backgroundColor: colors.surfaceMuted, borderColor: colors.line, color: colors.ink }]}
                      value={chainId}
                    />
                  </View>
                  <View style={!stacked && styles.domainField}>
                    <Text style={[styles.fieldLabel, { color: colors.inkSoft }]}>Safe domain</Text>
                    <View style={[styles.segmented, { backgroundColor: colors.surfaceMuted, borderColor: colors.line }]}>
                      {[
                        ['Auto', 0],
                        ['v1.1', 1],
                        ['v1.3+', 3],
                      ].map(([label, value]) => (
                        <Pressable
                          accessibilityRole="button"
                          accessibilityState={{ selected: version === value }}
                          key={String(value)}
                          onPress={() => { invalidateReview(); setVersion(Number(value)); }}
                          style={[styles.segment, version === value && { backgroundColor: colors.surface }]}
                        >
                          <Text style={[styles.segmentText, { color: version === value ? colors.ink : colors.inkFaint }]}>{label}</Text>
                        </Pressable>
                      ))}
                    </View>
                  </View>
                </View>

                {error ? (
                  <View style={[styles.error, { backgroundColor: colors.criticalMuted, borderColor: colors.critical }]}>
                    <Ionicons name="alert-circle-outline" size={18} color={colors.critical} />
                    <Text style={[styles.errorText, { color: colors.ink }]}>{error}</Text>
                  </View>
                ) : null}

                <Pressable
                  accessibilityRole="button"
                  disabled={working || jsonText.trim().length === 0}
                  onPress={review}
                  style={({ pressed }) => [
                    styles.reviewButton,
                    { backgroundColor: colors.accent, opacity: working || jsonText.trim().length === 0 ? 0.45 : pressed ? 0.82 : 1 },
                  ]}
                >
                  {working ? <ActivityIndicator color={colors.onAccent} /> : <Ionicons name="scan" size={19} color={colors.onAccent} />}
                  <Text style={[styles.reviewText, { color: colors.onAccent }]}>{working ? 'Reviewing locally' : 'Review transaction'}</Text>
                </Pressable>
                <Text style={[styles.boundary, { color: colors.inkFaint }]}>Use public test data only. Compare the full hash with a trusted display.</Text>
              </View>

              <View onLayout={event => { resultOffset.current = event.nativeEvent.layout.y; }} style={[styles.resultColumn, wide && styles.resultColumnWide]}>
                {result ? (
                  <ReviewResult result={result} />
                ) : (
                  <View style={[styles.empty, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                    <Ionicons name="finger-print-outline" size={34} color={colors.accent} />
                    <Text style={[styles.emptyTitle, { color: colors.ink }]}>The exact review appears here</Text>
                    <Text style={[styles.emptyText, { color: colors.inkSoft }]}>You will see the locally recomputed hash, signed fields and every finding before you approve elsewhere.</Text>
                  </View>
                )}
              </View>
            </View>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1 },
  stack: { flexDirection: 'column', alignItems: 'stretch' },
  scroll: { padding: 16, paddingBottom: 36 },
  maxWidth: { alignSelf: 'center', maxWidth: 1180, width: '100%' },
  localStrip: { alignItems: 'center', borderRadius: 7, borderWidth: 1, flexDirection: 'row', gap: 8, marginTop: 12, paddingHorizontal: 11, paddingVertical: 9 },
  localDot: { borderRadius: 4, height: 7, width: 7 },
  localText: { flex: 1, fontSize: 12.5, lineHeight: 18 },
  workspace: { gap: 14, marginTop: 14 },
  workspaceWide: { alignItems: 'flex-start', flexDirection: 'row' },
  inputPanel: { borderRadius: 8, borderWidth: 1, padding: 16 },
  inputPanelWide: { flexBasis: 390, flexGrow: 0, flexShrink: 0 },
  resultColumn: { minWidth: 0 },
  resultColumnWide: { flex: 1 },
  panelHeading: { alignItems: 'center', flexDirection: 'row', justifyContent: 'space-between' },
  kicker: { fontSize: 10, fontWeight: '800', letterSpacing: 0 },
  heading: { fontSize: 18, fontWeight: '700', letterSpacing: 0, marginTop: 2 },
  exampleButton: { alignItems: 'center', flexDirection: 'row', gap: 5, minHeight: 44, padding: 6 },
  exampleText: { fontSize: 12.5, fontWeight: '600' },
  helper: { fontSize: 12.5, lineHeight: 18, marginTop: 14 },
  toolRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 },
  toolButton: { alignItems: 'center', borderRadius: 6, borderWidth: 1, flexDirection: 'row', gap: 7, justifyContent: 'center', minHeight: 44, paddingHorizontal: 13 },
  toolText: { fontSize: 13, fontWeight: '600' },
  editor: { borderRadius: 7, borderWidth: 1, fontFamily: 'monospace', fontSize: 12.5, lineHeight: 18, marginTop: 10, height: 184, padding: 12 },
  fieldsRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  chainField: { flexBasis: 105 },
  domainField: { flex: 1 },
  fieldLabel: { fontSize: 11.5, marginBottom: 6 },
  smallInput: { borderRadius: 6, borderWidth: 1, fontSize: 14, minHeight: 46, paddingHorizontal: 11 },
  segmented: { borderRadius: 7, borderWidth: 1, flexDirection: 'row', minHeight: 46, padding: 3 },
  segment: { alignItems: 'center', borderRadius: 5, flex: 1, justifyContent: 'center' },
  segmentText: { fontSize: 11.5, fontWeight: '700' },
  error: { alignItems: 'flex-start', borderRadius: 7, borderWidth: 1, flexDirection: 'row', gap: 8, marginTop: 12, padding: 11 },
  errorText: { flex: 1, fontSize: 12.5, lineHeight: 18 },
  reviewButton: { alignItems: 'center', borderRadius: 7, flexDirection: 'row', gap: 8, justifyContent: 'center', marginTop: 14, minHeight: 48 },
  reviewText: { fontSize: 14, fontWeight: '700' },
  boundary: { fontSize: 11.5, lineHeight: 17, marginTop: 10, textAlign: 'center' },
  empty: { alignItems: 'center', borderRadius: 8, borderWidth: 1, minHeight: 280, justifyContent: 'center', padding: 30 },
  emptyTitle: { fontSize: 18, fontWeight: '700', letterSpacing: 0, marginTop: 14, textAlign: 'center' },
  emptyText: { fontSize: 13.5, lineHeight: 20, marginTop: 7, maxWidth: 420, textAlign: 'center' },
});
