import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { useColors } from '@/constants/theme';
import { connect, DEFAULT, useConnection } from '@/store/connection';
import { PrimaryButton } from './ui';

export function ConnectionScreen() {
  const colors = useColors();
  const { status, address, message, editing } = useConnection();
  const [input, setInput] = useState('');
  const busy = status === 'connecting';
  const connected = status === 'connected';
  return (
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{
      flexGrow: 1, justifyContent: 'center', backgroundColor: colors.canvas, padding: 24,
    }}>
      <View style={{ width: '100%', maxWidth: 440, alignSelf: 'center', gap: 16 }}>
        <Image source={require('../assets/images/aquatrack-logo.png')} resizeMode="contain"
          style={{ width: 100, height: 100, alignSelf: 'center' }} />
        <Text style={{ color: colors.ink, fontSize: 26, fontWeight: '800', textAlign: 'center' }}>AquaTrack</Text>
        <View style={{ backgroundColor: colors.surface, padding: 20, borderRadius: 20, gap: 14 }}>
          {busy && <ActivityIndicator color={colors.ocean} />}
          <Text accessibilityLiveRegion="polite" style={{ color: colors.ocean, fontSize: 19, fontWeight: '700' }}>
            {busy ? 'Connecting…' : connected ? 'Connected' : 'Disconnected'}
          </Text>
          <Text style={{ color: colors.ink }}>{address}</Text>
          {!!message && <Text style={{ color: colors.muted }}>{message}</Text>}
          {(!connected || editing) && <>
            <PrimaryButton disabled={busy} label={connected ? 'Keep current connection' : 'Retry saved address'}
              onPress={() => void connect()} />
            {address !== DEFAULT && <Pressable disabled={busy} onPress={() => void connect(DEFAULT)}>
              <Text style={{ color: colors.ocean }}>Try aquatrack.local</Text>
            </Pressable>}
            <Text style={{ color: colors.ink }}>Hub hostname or private IP address</Text>
            <TextInput value={input} onChangeText={setInput} placeholder="aquatrack.local:8000"
              placeholderTextColor={colors.muted} autoCapitalize="none" autoCorrect={false}
              style={{ borderColor: colors.line, borderWidth: 1, borderRadius: 12, padding: 14, color: colors.ink }} />
            <Text style={{ color: colors.muted }}>Use trusted home Wi-Fi only. Changing the address signs you out.</Text>
            <PrimaryButton disabled={busy || !input.trim()} label="Connect" onPress={() => void connect(input)} />
          </>}
        </View>
      </View>
    </ScrollView>
  );
}
