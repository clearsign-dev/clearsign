import { type RefObject, useLayoutEffect, useRef } from 'react';
import {
  AccessibilityInfo, Keyboard, Pressable, StyleSheet, Text, View,
  type ScrollViewInstance, type ViewInstance,
} from 'react-native';
import type { Draft } from '../core/useDraftForm';
import { useColors } from '../theme';

type Props = {
  field: Draft;
  active: boolean;
  scroll: RefObject<ScrollViewInstance | null>;
  onKeep: () => void;
};

// Mounted immediately above the affected editor. Measure against the scroll
// content so nested panels, wrapped text and two simultaneous errors all work.
export function DraftNotice({ field, active, scroll, onKeep }: Props) {
  const colors = useColors();
  const notice = useRef<ViewInstance>(null);
  const hasText = !!field.text.trim();
  const message = field.label + '. ' + field.issue + (hasText
    ? ' Previous text kept. Retry, edit or confirm it below.'
    : ' Try again or enter text below.');

  useLayoutEffect(() => {
    if (!active) return;
    Keyboard.dismiss();
    let disposed = false;
    const frame = requestAnimationFrame(() => {
      if (disposed) return;
      const content = scroll.current?.getInnerViewRef();
      if (content) notice.current?.measureLayout(content, (_, y) => {
        if (!disposed) scroll.current?.scrollTo({ y: Math.max(0, y - 12), animated: false });
      });
      AccessibilityInfo.announceForAccessibility(message);
    });
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
    };
  }, [active, field, message, scroll]);

  return (
    <View ref={notice} collapsable={false}
      style={[styles.box, { backgroundColor: colors.criticalMuted, borderColor: colors.critical }]}>
      <Text accessibilityRole="alert" style={[styles.message, { color: colors.ink }]}>{message}</Text>
      {hasText && (
        <Pressable accessibilityRole="button" accessibilityLabel={'Use previous text for ' + field.label}
          onPress={onKeep} style={styles.action}>
          <Text style={[styles.link, { color: colors.accent }]}>Use previous text</Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { marginTop: 8, padding: 12, borderRadius: 8, borderWidth: 1 },
  message: { fontSize: 14, lineHeight: 21 },
  action: { minHeight: 44, justifyContent: 'center' },
  link: { fontSize: 14, fontWeight: '600' },
});
