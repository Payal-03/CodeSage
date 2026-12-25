import React from 'react'
import { motion } from 'framer-motion'

export default function PageHeader({ note, title }) {
  return (
    <motion.header
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22 }}
      className="m-0"
    >
      <span className="note-tag">{note}</span>
      <h1 className="font-display text-[52px] sm:text-[72px] leading-none text-ink mt-2 mb-0 font-normal">
        {title}
      </h1>
    </motion.header>
  )
}
