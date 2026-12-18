globalThis.__AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, blocks, host } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h, onMounted, ref } = vue

  return defineComponent({
    name: 'VirtualDisplayTool',
    props: { panel: { type: Object, required: true } },
    setup(props) {
      const panel = host.usePanel(props.panel)
      const t = key => panel.t('panel.' + key)
      const form = {
        ...panel,
        groups: computed(() =>
          panel.groups.value.map(group => ({
            ...group,
            hints: group.hints.filter(hint => ['auto_attach', 'refresh'].includes(hint.field)),
          }))
        ),
      }
      const running = ref('')
      const localError = ref('')
      async function run(action) {
        if (running.value) return
        running.value = action
        try {
          if (action !== 'status') {
            const { confirmed } = await panel.confirm({
              title: t(action),
              message: t(action + 'Confirm'),
              confirmText: t(action),
              danger: action === 'detach',
            })
            if (!confirmed) return
          }
          if (!panel.requestLocal) throw new Error('local_tool_unavailable')
          const response = await panel.requestLocal(action === 'status' ? 'GET' : 'POST', '/' + action)
          if (!response.ok) {
            localError.value = response.status === 409 ? 'blocked' : 'local'
            return
          }
          localError.value = ''
          if (action !== 'status') {
            const { error, result, driver } = response.data
            const code = error || result || driver
            panel.notify(['passed', 'detached'].includes(code) ? 'success' : 'warning', t(code))
          }
        } catch (error) {
          localError.value = error.message === 'local_tool_unavailable' ? 'local' : 'error'
        } finally {
          running.value = ''
        }
      }
      onMounted(() => run('status'))

      return () => {
        const { state = 'pending', detail, result } = panel.values.value.display ?? {}
        const disabled = panel.locked.value || panel.busy.value || !!running.value || state === 'unsupported'
        const type = ['ready', 'attached'].includes(state) ? 'success'
          : state === 'pending' ? 'info' : ['waiting', 'missing', 'unsupported'].includes(state) ? 'warning' : 'error'
        return h('div', { class: 'vdd-tool' }, [
          h(blocks.DeclarativeGroup, { panel: form, groups: ['display'] }),
          h('div', { class: 'vdd-note' }, t('note')),
          h('div', { class: 'vdd-toolbar' }, [
            h('span', { class: 'vdd-title' }, t('title')),
            h(antd.Button, {
              type: 'link',
              onClick: () => panel.openExternal('https://github.com/nomi-san/parsec-vdd/releases/latest'),
            }, () => t('download')),
            ...['check', 'detach'].map(action =>
              h(antd.Button, {
                danger: action === 'detach',
                disabled: disabled || (action === 'detach' && !detail),
                loading: running.value === action,
                onClick: () => run(action),
              }, () => t(action))
            ),
          ]),
          h(antd.Alert, { showIcon: true, type: localError.value ? 'warning' : type, role: 'status' }, {
            message: () => h('div', { class: 'vdd-message' }, [t(state), detail].filter(Boolean).join(' · ')),
            description: () => {
              const hint = localError.value || (state === 'missing' ? 'install' : result)
              return hint ? h('div', { class: 'vdd-message' }, t(hint)) : null
            },
          }),
        ])
      }
    },
  })
})()
