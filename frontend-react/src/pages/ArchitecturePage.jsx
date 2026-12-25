import React, { useEffect, useMemo, useState } from 'react'
import { Background, Controls, ReactFlow } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { FileCode2, Info } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import StickyCard from '../components/common/StickyCard'
import { useCodeSage } from '../context/CodeSageContext'
import { groupFilesByDirectory, shortRepoName } from '../utils/repo'

const NODE_COLORS = ['#C9D9E9', '#D2E2CF', '#E9C5CC', '#F0D66B']

export default function ArchitecturePage() {
  const { repoId, scanStats } = useCodeSage()
  const [selectedDir, setSelectedDir] = useState(null)

  useEffect(() => {
    setSelectedDir(null)
  }, [repoId])

  const groups = useMemo(
    () => groupFilesByDirectory(scanStats?.files || []),
    [scanStats]
  )

  const { nodes, edges } = useMemo(() => {
    if (!groups.length) return { nodes: [], edges: [] }

    const rootId = '__repo_root__'
    const builtNodes = [
      {
        id: rootId,
        position: { x: 260, y: 20 },
        data: { label: `✶ ${shortRepoName(repoId) || 'repository'}` },
        style: {
          background: '#24221F',
          color: '#FFFDF7',
          border: '1px solid #24221F',
          borderRadius: 0,
          padding: '10px 18px',
          fontFamily: "'IBM Plex Mono', monospace",
          fontSize: 13,
          fontWeight: 600,
        },
      },
    ]

    const builtEdges = []
    const cols = 3
    groups.forEach((group, idx) => {
      const col = idx % cols
      const row = Math.floor(idx / cols)
      const nodeId = `dir:${group.directory}`
      const bg = NODE_COLORS[idx % NODE_COLORS.length]
      builtNodes.push({
        id: nodeId,
        position: { x: 40 + col * 240, y: 120 + row * 120 },
        data: {
          label: `${group.directory} (${group.files.length})`,
          directory: group.directory,
        },
        style: {
          background: bg,
          color: '#24221F',
          border: '1px solid #24221F',
          borderRadius: 0,
          padding: '10px 14px',
          fontFamily: "'IBM Plex Mono', monospace",
          fontSize: 12,
          boxShadow: '2px 3px 0 #D8D0C2',
          minWidth: 185,
        },
      })
      builtEdges.push({
        id: `edge-${rootId}-${nodeId}`,
        source: rootId,
        target: nodeId,
        style: { stroke: '#716A5D', strokeWidth: 1.5, strokeDasharray: '4 3' },
      })
    })

    return { nodes: builtNodes, edges: builtEdges }
  }, [groups, repoId])

  const selectedGroup = useMemo(
    () => groups.find((g) => g.directory === selectedDir) || null,
    [groups, selectedDir]
  )

  return (
    <>
      <PageHeader note="the map" title="Architecture explorer" />

      {!scanStats || !groups.length ? (
        <section className="paper-sheet border-t-[14px] border-t-sage min-h-[260px]">
          <h2 className="m-0 mb-2 font-display text-[30px] leading-tight text-ink font-normal">
            No map yet
          </h2>
          <p className="m-0 text-muted text-[15px]">
            Relationships are drawn only from what the scan finds.
          </p>
          <div className="flex flex-wrap gap-3 mt-6">
            <div className="dashed-slot flex-1 basis-[200px]">repository structure</div>
            <div className="dashed-slot flex-1 basis-[200px]">module dependencies</div>
            <div className="dashed-slot flex-1 basis-[200px]">resolved calls</div>
            <div className="dashed-slot flex-1 basis-[200px]">unresolved calls</div>
          </div>
        </section>
      ) : (
        <>
          <div className="flex flex-wrap gap-5">
            <StickyCard
              label="directories"
              value={String(groups.length)}
              meta={`${scanStats.total_files} indexed files`}
              color="blue"
              tilt="-1deg"
            />
            <StickyCard
              label="code chunks"
              value={String(scanStats.total_chunks ?? 0)}
              meta="symbol-aware chunks"
              color="sage"
              tilt="1deg"
            />
            <StickyCard
              label="call graph api"
              value="Pending"
              meta="not exposed via HTTP yet"
              color="pink"
              tilt="-0.5deg"
            />
          </div>

          <div className="flex items-start gap-2.5 bg-surface border border-border border-l-4 border-l-butter px-4 py-3 text-[13px] text-ink">
            <Info size={16} className="shrink-0 mt-0.5 text-ink" />
            <span>
              This interactive map shows real directory modules returned by{' '}
              <code className="font-mono">POST /repository/scan</code>. Persisted cross-module
              call-graph edges exist on the backend (<code className="font-mono">load_repository_map</code>)
              but are not yet exposed over an HTTP endpoint — no edges are fabricated here.
            </span>
          </div>

          <div className="paper-sheet !p-0 overflow-hidden border-t-[14px] border-t-sage">
            <div className="h-[420px] w-full bg-paper/60">
              <ReactFlow
                nodes={nodes}
                edges={edges}
                fitView
                onNodeClick={(_, node) => {
                  if (node.data?.directory) {
                    setSelectedDir(node.data.directory)
                  }
                }}
              >
                <Background color="#D8D0C2" gap={24} />
                <Controls />
              </ReactFlow>
            </div>
          </div>

          {selectedGroup ? (
            <section className="paper-sheet !p-5 border-t-4 border-t-butter">
              <div className="flex items-center justify-between gap-2 mb-3">
                <h2 className="m-0 font-display text-[26px] text-ink font-normal">
                  {selectedGroup.directory}
                </h2>
                <span className="font-mono text-[12px] text-muted">
                  {selectedGroup.files.length} files · {selectedGroup.totalLines} lines
                </span>
              </div>
              <div className="flex flex-col gap-1.5">
                {selectedGroup.files.map((file) => (
                  <div
                    key={file.normalized_path}
                    className="flex items-center justify-between gap-3 font-mono text-[12px] px-3 py-2 border border-border bg-paper/50"
                  >
                    <span className="inline-flex items-center gap-2 break-all text-ink">
                      <FileCode2 size={13} className="shrink-0 text-muted" />
                      {file.normalized_path}
                    </span>
                    <span className="text-muted whitespace-nowrap">
                      {file.total_lines} lines · {file.extension}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ) : (
            <p className="m-0 text-muted font-mono text-[12px]">
              Click any module node above to inspect the files inside it.
            </p>
          )}
        </>
      )}
    </>
  )
}
