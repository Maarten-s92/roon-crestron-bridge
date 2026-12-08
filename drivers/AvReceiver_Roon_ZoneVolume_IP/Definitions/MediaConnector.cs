#region Copyright
// ---------------------------------------------------------------------------
// Copyright © 2026 to the present, Crestron Electronics®, Inc.
// All Rights Reserved.
// No part of this software may be reproduced in any form, machine
// or natural, without the express written consent of Crestron Electronics.
// Use of this source code is subject to the terms of the Crestron Software
// License Agreement under which you licensed this source code.
// ---------------------------------------------------------------------------
#endregion

using System.Collections.Generic;
using Crestron.DeviceDrivers.SDK.EntityModel.Attributes;

namespace RoonZoneVolume
{
    [EntityDataType(Id = "mediaDevice:Connector")]
    public sealed class MediaConnector
    {
        public MediaConnector(
            string name,
            string node,
            string group,
            ICollection<ContentAttribute> contentAttributes,
            string slotLabel,
            ConnectorType type,
            ICollection<string> mutuallyExclusiveConnectors,
            ICollection<string> compatibilityIds
        )
        {
            Name = name;
            Node = node;
            Group = group;
            ContentAttributes = contentAttributes;
            SlotLabel = slotLabel;
            Type = type;
            MutuallyExclusiveConnectors = mutuallyExclusiveConnectors;
            CompatibilityIds = compatibilityIds;
        }

        [EntityProperty]
        public ICollection<string> CompatibilityIds { get; private set; }

        [EntityProperty]
        public ICollection<ContentAttribute> ContentAttributes { get; private set; }

        [EntityProperty]
        public string Group { get; private set; }

        [EntityProperty]
        public ICollection<string> MutuallyExclusiveConnectors { get; private set; }

        [EntityProperty]
        public string Name { get; private set; }

        [EntityProperty]
        public string Node { get; private set; }

        [EntityProperty]
        public string SlotLabel { get; private set; }

        [EntityProperty]
        public ConnectorType Type { get; private set; }
    }
}
