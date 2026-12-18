import { Image, StyleSheet, Text, View } from 'react-native';

import { useColors } from '../theme';

export function BrandHeader() {
  const colors = useColors();
  return (
    <View style={styles.row}>
      <Image accessible={false} source={require('../../assets/icon.png')} style={styles.mark} />
      <View style={styles.copy}>
        <Text style={[styles.name, { color: colors.ink }]}>Taldoko</Text>
        <Text style={[styles.tagline, { color: colors.inkSoft }]}>Review Safe transactions offline</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: 11,
    minHeight: 48,
  },
  mark: {
    borderRadius: 8,
    height: 36,
    width: 36,
  },
  copy: { flex: 1 },
  name: { fontSize: 18, fontWeight: '700', letterSpacing: 0 },
  tagline: { fontSize: 11.5, letterSpacing: 0, marginTop: 1 },
});
