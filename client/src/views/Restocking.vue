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
        <label class="budget-label" for="budget-slider">{{ t('restocking.budgetControl') }}</label>
        <div class="budget-row">
          <input
            id="budget-slider"
            v-model.number="budget"
            type="range"
            min="0"
            :max="maxBudget"
            :step="step"
            class="budget-slider"
          />
          <span class="budget-value">{{ money(budget) }}</span>
        </div>
        <p class="rule-note">{{ t('restocking.rule') }}</p>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ money(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.plannedSpend') }}</div>
          <div class="stat-value">{{ money(plannedSpend) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ money(remaining) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.itemsToOrder') }}</div>
          <div class="stat-value">{{ recommendation.length }}</div>
        </div>
      </div>

      <div v-if="placedOrder" class="success-message">
        <div><strong>{{ t('restocking.orderPlaced', { id: placedOrder.id }) }}</strong></div>
        <div>{{ t('restocking.expectedDelivery', { date: formatDate(placedOrder.expected_delivery_date) }) }}</div>
        <div>{{ t('restocking.leadTime', { days: placedOrder.lead_time_days }) }}</div>
        <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="orderError" class="error">{{ orderError }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendation') }}</h3>
          <button
            class="place-order-btn"
            :disabled="recommendation.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>
        <div v-if="recommendation.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.itemName') }}</th>
                <th>{{ t('restocking.table.currentDemand') }}</th>
                <th>{{ t('restocking.table.forecastedDemand') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in recommendation" :key="line.item_sku">
                <td><strong>{{ line.item_sku }}</strong></td>
                <td>{{ line.item_name }}</td>
                <td>{{ line.current_demand }}</td>
                <td>{{ line.forecasted_demand }}</td>
                <td><strong>{{ line.quantity }}</strong></td>
                <td>{{ money(line.unit_cost) }}</td>
                <td><strong>{{ money(line.line_cost) }}</strong></td>
                <td><span class="badge info">{{ line.lead_time_days }}</span></td>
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
import { formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale } = useI18n()
    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const orderError = ref(null)
    const placedOrder = ref(null)

    const money = (amount) => formatCurrencyWithDecimals(amount, currentCurrency.value, 2)

    // Total cost of restocking every positive gap (the slider maximum)
    const totalGapCost = computed(() =>
      forecasts.value.reduce((sum, f) => {
        const gap = f.forecasted_demand - f.current_demand
        return gap > 0 ? sum + gap * f.unit_cost : sum
      }, 0)
    )
    const maxBudget = computed(() => Math.ceil(totalGapCost.value))
    // Roughly 100 slider positions, in whole-dollar steps
    const step = computed(() => Math.max(1, Math.round(maxBudget.value / 100)))

    // Greedy recommendation: only items whose forecast exceeds current demand
    // (gap > 0) are candidates. They are taken biggest gap first; each line orders
    // exactly `gap` units. A line is taken whole if it fits in the remaining
    // budget, otherwise it is skipped and the next item is tried. Never overspends.
    const recommendation = computed(() => {
      const candidates = forecasts.value
        .map(f => ({ ...f, gap: f.forecasted_demand - f.current_demand }))
        .filter(f => f.gap > 0)
        .sort((a, b) => b.gap - a.gap)

      let remainingBudget = budget.value
      const lines = []
      for (const item of candidates) {
        const lineCost = item.gap * item.unit_cost
        if (lineCost <= remainingBudget) {
          lines.push({ ...item, quantity: item.gap, line_cost: lineCost })
          remainingBudget -= lineCost
        }
      }
      return lines
    })

    const plannedSpend = computed(() => recommendation.value.reduce((s, l) => s + l.line_cost, 0))
    const remaining = computed(() => Math.max(0, budget.value - plannedSpend.value))

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return '-'
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric', month: 'short', day: 'numeric'
      })
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Default to half of the full restock cost
        budget.value = Math.round(maxBudget.value / 2)
      } catch (err) {
        error.value = t('restocking.loadError', { message: err.message })
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (recommendation.value.length === 0 || submitting.value) return
      submitting.value = true
      orderError.value = null
      placedOrder.value = null
      try {
        placedOrder.value = await api.createRestockingOrder({
          items: recommendation.value.map(l => ({ item_sku: l.item_sku, quantity: l.quantity }))
        })
      } catch (err) {
        orderError.value = t('restocking.orderError', { message: err.message })
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t, loading, error, budget, maxBudget, step, recommendation, plannedSpend,
      remaining, submitting, orderError, placedOrder, money, formatDate, placeOrder
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.5rem;
  margin-bottom: 1.5rem;
}

.budget-label {
  display: block;
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 0.75rem;
}

.budget-row {
  display: flex;
  align-items: center;
  gap: 1.5rem;
}

.budget-slider {
  flex: 1;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
  min-width: 140px;
  text-align: right;
}

.rule-note {
  margin: 0.75rem 0 0;
  font-size: 0.813rem;
  color: #64748b;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:disabled {
  background: #94a3b8;
  cursor: not-allowed;
}

.success-message {
  background: #d1fae5;
  border: 1px solid #10b981;
  color: #065f46;
  border-radius: 8px;
  padding: 1rem 1.25rem;
  margin-bottom: 1.5rem;
}

.success-message a {
  color: #065f46;
  font-weight: 600;
}

.empty-state {
  padding: 1.5rem;
  color: #64748b;
  text-align: center;
}
</style>
