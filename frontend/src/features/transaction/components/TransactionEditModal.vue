<template>
  <v-dialog :model-value="modelValue" @update:model-value="emit('update:modelValue', $event)" max-width="700px" persistent>
    <v-card>
      <v-card-title class="d-flex align-center justify-space-between bg-secondary">
        <span class="text-h6">
          Editar Transação #{{ form.id }}
        </span>
        <v-btn
          icon="mdi-close"
          variant="text"
          @click="handleClose"
        />
      </v-card-title>

      <v-card-text class="pt-6">
        <v-form ref="formRef" v-model="formValid">
          <v-row>
            <v-col cols="12">
              <v-text-field
                v-model="form.contraParte"
                :label="form.operacao === 'COMPRA' ? 'Fornecedor' : 'Comprador'"
                :rules="[value => !!value || 'Contraparte é obrigatória']"
                variant="outlined"
                density="comfortable"
              />
            </v-col>

            <v-col cols="12">
              <v-textarea
                v-model="form.descricao"
                label="Descrição"
                rows="3"
                variant="outlined"
                density="comfortable"
              />
            </v-col>
          </v-row>
        </v-form>

        <!-- Mensagens de erro/sucesso -->
        <v-alert v-if="saveError" type="error" variant="tonal" class="mt-4">
          {{ saveError }}
        </v-alert>
        <v-alert v-if="saveSuccess" type="success" variant="tonal" class="mt-4">
          Transação atualizada com sucesso!
        </v-alert>
      </v-card-text>

      <v-card-actions>
        <v-spacer />
        <v-btn
          variant="text"
          @click="handleClose"
          :disabled="saving"
        >
          Cancelar
        </v-btn>
        <v-btn
          color="primary"
          variant="elevated"
          @click="handleSave"
          :loading="saving"
          :disabled="!formValid"
        >
          Salvar
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { ref, watch } from 'vue';
import { useTransactionEdit } from '../composables/useTransactionEdit';

const props = defineProps({
  modelValue: {
    type: Boolean,
    required: true
  },
  transaction: {
    type: Object,
    default: null
  }
});

const emit = defineEmits(['update:modelValue', 'saved']);

const { saving, saveError, saveSuccess, saveTransaction, resetState } = useTransactionEdit();

const formRef = ref(null);
const formValid = ref(false);

const form = ref({
  id: null,
  version: null,
  operacao: '',
  contraParte: '',
  descricao: '',
});

// Preenche o formulário quando a transação muda
watch(() => props.transaction, (newTransaction) => {
  if (newTransaction) {
    form.value = {
      id: newTransaction.id,
      version: newTransaction.version,
      operacao: newTransaction.operacao,
      contraParte: newTransaction.contraParte || '',
      descricao: newTransaction.descricao || '',
    };
  }
}, { immediate: true });

watch(() => props.modelValue, (isOpen) => {
  if (isOpen) {
    resetState();
  }
});

async function handleSave() {
  const { valid } = await formRef.value.validate();
  if (!valid) return;

  const payload = {
    version: form.value.version,
    counterparty: form.value.contraParte.trim(),
    description: form.value.descricao || null,
  };

  const result = await saveTransaction(form.value.id, payload);

  if (result.success) {
    
    emit('saved', { transaction: result.transaction });

    setTimeout(() => {
      emit('update:modelValue', false);
    }, 1500);
  }
}

function handleClose() {
  resetState();
  emit('update:modelValue', false);
}
</script>
