-- pandoc.utils.citeproc (in-process citeproc) exists since pandoc 2.19.1
PANDOC_VERSION:must_be_at_least {2,19,1}

local utils = require 'pandoc.utils'

--- The document's metadata
local meta

-- Storage for intermediate references
local allrefs
local split_refs = {}
local processed_entries = {}
local accumulated_refids = {}


-- Index variable for reference section (order)
local iref = 1

-- Save copied tables in `copies`, indexed by original table.
function deepcopy(orig, copies)
    copies = copies or {}
    local orig_type = type(orig)
    local copy
    if orig_type == 'table' then
        if copies[orig] then
            copy = copies[orig]
        else
            copy = {}
            copies[orig] = copy
            for orig_key, orig_value in next, orig, nil do
                copy[deepcopy(orig_key, copies)] = deepcopy(orig_value, copies)
            end
            setmetatable(copy, deepcopy(getmetatable(orig), copies))
        end
    elseif orig_type == 'userdata' and orig.clone then
        -- pandoc 3.x AST elements are userdata; use their built-in clone()
        copy = orig:clone()
    else -- number, string, boolean, etc
        copy = orig
    end
    return copy
end

-- stackoverflow
function table.contains(table, element)
  for _, value in pairs(table) do
    if value == element then
      return true
    end
  end
  return false
end


local function run_citeproc (doc)
  -- In-process, so it does not spawn a pandoc that inherits this filter chain
  return pandoc.utils.citeproc(doc)
end

-- Populate the multi-refs div with references
local function check_div (div)
  if table.contains(div.classes, "multi-refs") then
    print("Populating bibliography for multi-refs div, number: ", iref)
    div.content = split_refs[iref]
    iref = iref+1
  end
  return div
end

local function make_refs_subset(allrefs, subset_ids)
  local local_refs_subset = deepcopy(allrefs)
  local_refs_subset.content = {}
  local i = 1
  for k,v in pairs(allrefs.content) do
    already_included = false
    for idnum, refid in pairs(subset_ids) do
      if "ref-"..refid==v.identifier then
        print(k, idnum, refid, v.identifier)
        if processed_entries[v.identifier] then
          print("reference included in previous bibliography:", v.identifier)
          already_included = true
        end
        if meta['multiref_no_duplicates'] and already_included then
          print("skipping")
        else
          local_refs_subset.content[i] = v
          i = i+1
          processed_entries[v.identifier] = v.identifier
        end
        -- subset_ids holds one entry per citation *instance*, so a work cited
        -- more than once in this section matches repeatedly. Stop at the first
        -- match: each reference belongs in a bibliography exactly once.
        break
      end
    end
  end
  table.insert(split_refs, {local_refs_subset})
end

local function recurse(content)
  for k,v in pairs(content) do
    -- print(k, type(v))
    if type(v) == 'table' or type(v) == 'userdata' then
      if v.mode then
      -- if v.mode and (v.mode == "NormalCitation" or v.mode == "AuthorInText") then
        table.insert(accumulated_refids, v.id)
      end
      if v.content and v.classes and table.contains(v.classes, "multi-refs") then
        print("Found a multi-refs div. Ref count:", #accumulated_refids)
        make_refs_subset(allrefs, accumulated_refids)
        accumulated_refids = {} -- clear it
      end
      recurse(v)
      -- end
    end
  end
end


local function traverse_doc(doc)
  -- get the complete citation table, which we will use to
  -- create the split versions
  doc_with_cites = run_citeproc(doc)
  allrefs = doc_with_cites.blocks:find_if(function (b)
    return b.identifier == 'refs'
  end)
  if not allrefs then
    return nil
  end
  -- allrefs is the table of all references. print its count
  print("Total citations: ", #allrefs.content)

  -- pandoc divides a doc into 'blocks', based on level-1 headings
  -- go through each of these
  for block_id,block_data in pairs(doc.blocks) do
    recurse(block_data)
  end
end

--- Drop the references div and bibliography header that a --citeproc run
--- *before* this filter already added (markmeld's default command puts
--- --citeproc ahead of lua filters), so the sections are split from a clean doc.
local remove_prior_citeproc_results = {
  Header = function (header)
    return header.identifier == 'bibliography'
      and {}
      or nil
  end,
  Div = function (div)
    return div.identifier == 'refs'
      and {}
      or nil
  end
}

--- Set up: wrap all sections in Div elements.
function set_up_document (doc)
  -- save meta for other filter functions
  meta = doc.meta
  local sections = utils.make_sections(true, nil, doc.blocks)
  return pandoc.Pandoc(sections, doc.meta)
end

--- Final cleanup: prevent external --citeproc from running after this filter
--- This makes the filter work correctly even if --citeproc is called after it
--- We clear the bibliography and references metadata so external citeproc has nothing to process
--- Set multiref_keep_bibliography: true in metadata to disable this behavior
local function final_cleanup(doc)
  -- Remove top-level refs div if present
  local cleaned_blocks = pandoc.List()
  for i, block in ipairs(doc.blocks) do
    if block.identifier ~= 'refs' and block.identifier ~= 'bibliography' then
      cleaned_blocks:insert(block)
    else
      print("Removing top-level refs/bibliography div created by external --citeproc")
    end
  end
  doc.blocks = cleaned_blocks

  -- Clear bibliography metadata to prevent external citeproc from re-processing
  -- Our refs are already embedded in multi-refs divs, so we don't need citeproc anymore
  -- Users can set multiref_keep_bibliography: true to disable this clearing
  if not (meta['multiref_keep_bibliography'] and meta['multiref_keep_bibliography']) then
    doc.meta.bibliography = nil
    doc.meta.references = nil
    print("Cleared bibliography metadata to prevent external --citeproc from re-processing")
    print("(Set multiref_keep_bibliography: true to disable this behavior)")
  else
    print("Keeping bibliography metadata (multiref_keep_bibliography is set)")
  end

  return doc
end

return {
  remove_prior_citeproc_results,
  {Pandoc = set_up_document},
  {Pandoc = traverse_doc},
  {Div = check_div},
  -- Final cleanup to handle --citeproc running after this filter
  {Pandoc = final_cleanup},
}
