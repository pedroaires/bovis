<template>
  <v-container class="fill-height" fluid>
    <v-row align="center" justify="center">
      <v-col cols="12" sm="8" md="5" lg="4">
        <v-card class="pa-4">
          <v-card-title class="text-h5">Entrar no Bovis</v-card-title>
          <v-card-text>
            <v-alert v-if="error" type="error" variant="tonal" class="mb-4">
              {{ error }}
            </v-alert>
            <v-form @submit.prevent="submit">
              <v-text-field
                v-model.trim="email"
                label="E-mail"
                type="email"
                autocomplete="username"
                :rules="[value => !!value || 'Informe seu e-mail']"
                required
              />
              <v-text-field
                v-model="password"
                label="Senha"
                type="password"
                autocomplete="current-password"
                :rules="[value => !!value || 'Informe sua senha']"
                required
              />
              <v-btn
                type="submit"
                color="primary"
                block
                :loading="loading"
                :disabled="!email || !password"
              >
                Entrar
              </v-btn>
            </v-form>
          </v-card-text>
        </v-card>
      </v-col>
    </v-row>
  </v-container>
</template>

<script setup>
import { ref } from 'vue';
import { useRouter } from 'vue-router';
import { getApiErrorMessage } from '@/services/api';
import { signIn } from '../authService';

const router = useRouter();
const email = ref('');
const password = ref('');
const loading = ref(false);
const error = ref(null);

async function submit() {
  loading.value = true;
  error.value = null;
  try {
    await signIn({ email: email.value, password: password.value });
    await router.replace({ name: 'Home' });
  } catch (requestError) {
    error.value = getApiErrorMessage(requestError, 'Não foi possível entrar.');
  } finally {
    loading.value = false;
  }
}
</script>
