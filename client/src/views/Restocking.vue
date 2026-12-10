<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-header">
          <label for="budget-slider" class="budget-label">{{ t('restocking.budget') }}</label>
          <span class="budget-value">{{ formatCurrency(budget, currentCurrency) }}</span>
        </div>
        <input
          id="budget-slider"
          v-model.number="budget"
          type="range"
          min="0"
          max="250000"
          step="1000"
          class="budget-slider"
        />
        <div class="budget-scale">
          <span>{{ formatCurrency(0, currentCurrency) }}</span>
          <span>{{ formatCurrency(250000, currentCurrency) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.summary.totalSpent') }}</div>
          <div class="stat-value">{{ formatCurrencyWithDecimals(totalSpent, currentCurrency, 2) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.summary.remainingBudget') }}</div>
          <div class="stat-value">{{ formatCurrencyWithDecimals(remainingBudget, currentCurrency, 2) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.summary.longestLeadTime') }}</div>
          <div class="stat-value">{{ t('restocking.summary.days', { count: longestLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ recommendations.length }})</h3>
          <div class="order-actions">
            <button
              type="button"
              class="place-order-btn"
              :disabled="selectedItems.length === 0 || submitting"
              @click="placeOrder"
            >
              {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
            </button>
          </div>
        </div>

        <div v-if="submitError" class="message message-error">{{ submitError }}</div>
        <div v-if="createdOrder" class="message message-success">
          {{ t('restocking.success', { orderNumber: createdOrder.order_number }) }}
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="recommendations.length === 0" class="empty-state">
          {{ t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check"></th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.supplier') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineCost') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommendations" :key="rec.sku" :class="{ unselected: !isSelected(rec.sku) }">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="isSelected(rec.sku)"
                    :aria-label="t('restocking.selectItem', { name: rec.name })"
                    @change="toggleItem(rec.sku)"
                  />
                </td>
                <td>
                  <strong>{{ rec.sku }}</strong>
                  <div class="item-sub">{{ rec.name }}</div>
                </td>
                <td>{{ rec.supplier }}</td>
                <td>{{ rec.quantity.toLocaleString() }}</td>
                <td>{{ formatCurrencyWithDecimals(rec.unit_cost, currentCurrency, 2) }}</td>
                <td><strong>{{ formatCurrencyWithDecimals(rec.line_total, currentCurrency, 2) }}</strong></td>
                <td>{{ rec.lead_time_days }}</td>
                <td>
                  <span :class="['badge', rec.trend]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(50000)
    const deselected = ref(new Set())
    const submitting = ref(false)
    const submitError = ref(null)
    const createdOrder = ref(null)

    const growth = (f) => {
      if (!f.current_demand) return 0
      return (f.forecasted_demand - f.current_demand) / f.current_demand
    }

    // Greedy budget fill: rank increasing-demand items first (then by growth %),
    // buy each item's full forecasted demand while it fits, and let only the first
    // item that doesn't fit take a partial quantity. Decreasing-trend items are skipped.
    const recommendations = computed(() => {
      const ranked = forecasts.value
        .filter(f => f.trend === 'increasing' || f.trend === 'stable')
        .slice()
        .sort((a, b) => {
          const ra = a.trend === 'increasing' ? 0 : 1
          const rb = b.trend === 'increasing' ? 0 : 1
          if (ra !== rb) return ra - rb
          return growth(b) - growth(a)
        })

      const result = []
      let remaining = budget.value
      let partialUsed = false

      for (const f of ranked) {
        const needed = f.forecasted_demand
        if (!(needed > 0) || !(f.unit_cost > 0)) continue
        const fullCost = needed * f.unit_cost
        let quantity = 0
        if (fullCost <= remaining) {
          quantity = needed
        } else if (!partialUsed) {
          partialUsed = true
          quantity = Math.floor(remaining / f.unit_cost)
        }
        if (quantity > 0) {
          const lineTotal = Math.round(quantity * f.unit_cost * 100) / 100
          remaining -= lineTotal
          result.push({
            sku: f.item_sku,
            name: f.item_name,
            supplier: f.supplier,
            quantity,
            unit_cost: f.unit_cost,
            line_total: lineTotal,
            lead_time_days: f.lead_time_days,
            trend: f.trend
          })
        }
      }
      return result
    })

    const isSelected = (sku) => !deselected.value.has(sku)

    const toggleItem = (sku) => {
      const next = new Set(deselected.value)
      if (next.has(sku)) next.delete(sku)
      else next.add(sku)
      deselected.value = next
      createdOrder.value = null
    }

    const selectedItems = computed(() => recommendations.value.filter(r => isSelected(r.sku)))

    const totalSpent = computed(() =>
      Math.round(selectedItems.value.reduce((sum, r) => sum + r.line_total, 0) * 100) / 100
    )
    const remainingBudget = computed(() => Math.round((budget.value - totalSpent.value) * 100) / 100)
    const longestLeadTime = computed(() =>
      selectedItems.value.reduce((max, r) => Math.max(max, r.lead_time_days || 0), 0)
    )

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
      } catch (err) {
        error.value = t('restocking.loadFailed')
        console.error('Load error:', err)
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (selectedItems.value.length === 0 || submitting.value) return
      submitting.value = true
      submitError.value = null
      createdOrder.value = null
      try {
        createdOrder.value = await api.createRestockingOrder({
          budget: budget.value,
          items: selectedItems.value.map(r => ({ sku: r.sku, quantity: r.quantity }))
        })
      } catch (err) {
        const detail = err.response?.data?.detail
        submitError.value = typeof detail === 'string'
          ? detail
          : t('restocking.submitFailed')
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      currentCurrency,
      formatCurrency,
      formatCurrencyWithDecimals,
      loading,
      error,
      budget,
      recommendations,
      selectedItems,
      isSelected,
      toggleItem,
      totalSpent,
      remainingBudget,
      longestLeadTime,
      submitting,
      submitError,
      createdOrder,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.25rem 1.5rem;
  margin-bottom: 1.5rem;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  width: 100%;
  accent-color: #3b82f6;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.75rem;
  color: #64748b;
  margin-top: 0.25rem;
}

.col-check {
  width: 40px;
}

.item-sub {
  font-size: 0.813rem;
  color: #64748b;
}

tr.unselected td {
  opacity: 0.5;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.message {
  margin: 0 1.5rem 1rem;
  padding: 0.75rem 1rem;
  border-radius: 6px;
  font-size: 0.875rem;
}

.message-success {
  background: #d1fae5;
  color: #065f46;
}

.message-success a {
  margin-left: 0.5rem;
  color: #065f46;
  font-weight: 600;
}

.message-error {
  background: #fecaca;
  color: #991b1b;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}
</style>
