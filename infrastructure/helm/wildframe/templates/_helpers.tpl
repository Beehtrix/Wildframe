{{- define "wildframe.name" -}}
{{- printf "%s" .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "wildframe.labels" -}}
app.kubernetes.io/name: {{ include "wildframe.name" . }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "wildframe.dburl" -}}
postgresql://wildframe:$(POSTGRES_PASSWORD)@{{ .Values.infra.postgresHost }}:{{ .Values.infra.postgresPort }}/{{ .db }}
{{- end -}}

{{- define "wildframe.requireManagedExternal" -}}
{{- /* Production enforcement is keyed on .Values.environment, which the
       production values file sets, rather than on a namespace name. Both
       namespace checks are retained as secondary signals, so an operator
       cannot disable every production check by rendering production values
       into a renamed namespace. */}}
{{- $isProd := or (eq .Values.environment "production") (eq .Values.namespace "wildframe-production") (eq .Release.Namespace "wildframe-production") }}
{{- if $isProd }}
{{- if not .Values.external.postgres.enabled }}
{{- fail "production requires external.postgres.enabled=true with managed RDS endpoint (infra.postgresHost)" }}
{{- end }}
{{- if not .Values.external.redis.enabled }}
{{- fail "production requires external.redis.enabled=true with managed ElastiCache endpoint (infra.redisHost)" }}
{{- end }}
{{- if empty .Values.infra.postgresHost }}
{{- fail "production requires infra.postgresHost set to managed RDS endpoint" }}
{{- end }}
{{- if empty .Values.infra.redisHost }}
{{- fail "production requires infra.redisHost set to managed ElastiCache endpoint" }}
{{- end }}
{{- /* `empty` is a length test, not a trim test, so a whitespace-only
       value would sail through and render `key:` as null. */}}
{{- if empty (trim (default "" .Values.secrets.searchCursorSecretKey)) }}
{{- fail "production requires secrets.searchCursorSecretKey set to the key name holding the search cursor secret inside secrets.existingSecret" }}
{{- end }}
{{- /* Without METRICS_TOKEN every service's /metrics guard rejects all
       scrapes with 401 in production, so the cluster would silently have no
       service metrics. */}}
{{- if empty (trim (default "" .Values.secrets.metricsTokenKey)) }}
{{- fail "production requires secrets.metricsTokenKey set to the key name holding the /metrics bearer token inside secrets.existingSecret" }}
{{- end }}
{{- /* billing-service's own settings validator rejects placeholder Stripe
       credentials in production, so without these keys its pod crash-loops. */}}
{{- if empty (trim (default "" .Values.secrets.stripeApiKeyKey)) }}
{{- fail "production requires secrets.stripeApiKeyKey set to the key name holding the Stripe API key inside secrets.existingSecret" }}
{{- end }}
{{- if empty (trim (default "" .Values.secrets.stripeWebhookSecretKey)) }}
{{- fail "production requires secrets.stripeWebhookSecretKey set to the key name holding the Stripe webhook secret inside secrets.existingSecret" }}
{{- end }}
{{- /* auth-service and streaming-service refuse to start in production without
       these, so an empty key name would silently drop the env var. */}}
{{- if empty (trim (default "" .Values.secrets.jwtPrivateKeyKey)) }}
{{- fail "production requires secrets.jwtPrivateKeyKey set to the key name holding the auth-service JWT private key (PEM) inside secrets.existingSecret" }}
{{- end }}
{{- if empty (trim (default "" .Values.secrets.playbackUrlSigningSecretKey)) }}
{{- fail "production requires secrets.playbackUrlSigningSecretKey set to the key name holding the playback URL signing secret inside secrets.existingSecret" }}
{{- end }}
{{- if empty .Values.secrets.existingSecret }}
{{- fail "production requires secrets.existingSecret naming the Secret that holds runtime credentials" }}
{{- end }}
{{- $forbiddenPg := list "postgres" "postgres-prod" "postgres-staging" }}
{{- if has .Values.infra.postgresHost $forbiddenPg }}
{{- fail (printf "production infra.postgresHost %q is in-cluster and not allowed; set to RDS endpoint" .Values.infra.postgresHost) }}
{{- end }}
{{- $forbiddenRedis := list "redis" "redis-master" "redis-master-prod" "redis-master-staging" }}
{{- if has .Values.infra.redisHost $forbiddenRedis }}
{{- fail (printf "production infra.redisHost %q is in-cluster and not allowed; set to ElastiCache endpoint" .Values.infra.redisHost) }}
{{- end }}
{{- if and (empty .Values.external.postgres.cidrs) (empty .Values.external.postgres.fqdns) }}
{{- fail "production requires external.postgres.cidrs or fqdns set for NetworkPolicy egress (RDS)" }}
{{- end }}
{{- if and (empty .Values.external.redis.cidrs) (empty .Values.external.redis.fqdns) }}
{{- fail "production requires external.redis.cidrs or fqdns set for NetworkPolicy egress (ElastiCache)" }}
{{- end }}
{{- end }}
{{- end -}}
